"""Battery-only paired energy diagnostic using the same two prompts per arm."""

from pathlib import Path
import threading
import time
from uuid import uuid4

from allma_model.utils.generation_control import GenerationCancelled
from allma_model.utils.persistence import atomic_write_json
from .context_inference import conditions
from .native_backend import native_work


CASES = (
    ('Nel sacchetto ci sono 26 tessere, di cui 9 verdi. Ne aggiungo 4 tessere verdi. '
     'Quante tessere ci sono in tutto? Rispondi solo con un numero.', '30'),
    ('Ho 47 flaconi. Ne tolgo 8 e poi ne aggiungo 5. '
     'Quanti flaconi ho in tutto? Rispondi solo con un numero.', '44'),
)
ORDER = ('idle', 'allma', 'isolated', 'isolated', 'allma', 'idle')
PHASE_SECONDS = 32
SLOTS = (3,17)


def discharging(sample):
    return bool(sample and sample['plugged']==0 and sample['status']==3 and sample['current_ua']<0)


def energy_window(samples, start, end):
    window=[s for s in samples if start<=s['t']<=end]
    if len(window)<8 or not all(discharging(row) for row in window):
        return {'valid':False,'samples':len(window),'reason':'missing_or_powered_sample'}
    times=[s['t'] for s in window]
    gaps=[b-a for a,b in zip(times,times[1:])]
    seconds=times[-1]-times[0]
    if seconds < end-start-4 or max(gaps)>4 or min(gaps)<=0:
        return {'valid':False,'samples':len(window),'reason':'sampling_gap'}
    power=[-s['current_ua']*s['voltage_mv']/1_000_000 for s in window]
    mwh=sum((a+b)*dt/2 for a,b,dt in zip(power,power[1:],gaps))/3600
    return {'valid':True,'samples':len(window),'seconds':seconds,'mwh':mwh,'mean_w':mwh*3.6/seconds,
            'median_temperature_c':sorted(s['temperature_tenths'] for s in window)[len(window)//2]/10}


class WindowCancellation:
    def __init__(self,run,deadline):
        self.run,self.deadline=run,deadline

    def is_set(self):
        return (self.run.cancel_event.is_set() or self.run.source._shutdown_event.is_set()
                or not self.run.source._foreground or time.monotonic()>self.deadline)

    native_is_set=is_set


class EnergyComparisonRun:
    def __init__(self):
        from benchmark_iq import CognitiveBenchmark
        self.model=CognitiveBenchmark(profile='quick')
        self.cancel_event=self.model.cancel_event
        self.manifest={}
        self.summary=None

    def setup_brain(self, existing_brain):
        self.source=existing_brain
        self.model.setup_brain(existing_brain)
        self.report_path=str(Path(self.model.report_path).parent/f'energy_comparison_{uuid4().hex}.md')

    def _save(self):
        atomic_write_json(Path(self.report_path).with_suffix('.json'),self.summary)

    def _sample(self):
        sample=self.source.system_monitor.battery_power_sample()
        if sample:
            self.summary['samples'].append(dict(sample,t=time.monotonic()))
        return sample

    def _run_trial(self, arm, index, phase, deadline):
        core=self.model.brain
        prompt,expected=CASES[index]
        stop=WindowCancellation(self,deadline)
        start=time.monotonic()
        seed=917413+index
        if arm=='isolated':
            record=core.probe_model(prompt,max_tokens=160,thought_budget=48,seed=seed,cancel_event=stop)
            answer,generation=record['answer'],record['generation']
            native=bool(generation.get('backend'))
        else:
            user=f'BENCHMARK_ENERGY_{phase}_{index}'
            response=core.process_message(user,core.start_conversation(user),prompt,cancel_event=stop,
                context={'disable_answer_recall':True,'benchmark_seed':seed,'benchmark_max_tokens':160,
                         'benchmark_thought_budget':48,'benchmark_reasoning_sweep':True})
            answer,generation=response.content,response.metadata.get('generation',{})
            native=generation.get('llm_used') is not False and bool(generation.get('backend'))
        return {'case':index,'answer':answer,'correct':answer.strip()==expected,'native':native,
                'backend':generation.get('backend'),'duration_ms':1000*(time.monotonic()-start),
                'completion_tokens':generation.get('completion_tokens')}

    @native_work
    def run_tests(self, progress_callback=None):
        source=self.source
        with source._lock:
            if source._user_active.is_set() or getattr(source,'_benchmark_active',False) or not source._foreground:
                raise RuntimeError('ALLMA deve essere in primo piano e libera')
            source._user_active.set()
            source._benchmark_active=True
        stop='completed'
        self.summary={'phase':'waiting_for_unplug','samples':[],'blocks':[],'requests':[q for q,_ in CASES],
                      'order':list(ORDER),'backend':dict(getattr(source._llm,'backend_info',{})),
                      'whole_device':True,'personal_data_used':False}
        self._save()
        stop_sampler=threading.Event()
        sampler=None
        try:
            if not getattr(source._llm,'llm',None):
                raise RuntimeError('Modello conversazionale non caricato')
            if progress_callback:
                progress_callback(0,len(ORDER),'Scollega il cavo per iniziare')
            consecutive=0
            deadline=time.monotonic()+80
            while time.monotonic()<deadline and not self.cancel_event.is_set() and source._foreground:
                consecutive=consecutive+1 if discharging(self._sample()) else 0
                if consecutive>=3:
                    break
                self.cancel_event.wait(1)
            if consecutive<3:
                stop='unplugged_battery_not_confirmed'
                return
            self.summary['phase']='running'
            self._save()

            def sample_periodically():
                while not stop_sampler.is_set():
                    sample=self._sample()
                    if (not source._foreground or not discharging(sample)
                            or sample['temperature_tenths']>=405):
                        self.cancel_event.set()
                        break
                    stop_sampler.wait(.95)

            sampler=threading.Thread(target=sample_periodically,daemon=True)
            sampler.start()
            for i,arm in enumerate(ORDER):
                if self.cancel_event.is_set() or not source._foreground:
                    stop='interrupted'
                    break
                thermal=conditions(source).get('thermal_status')
                if thermal is None or thermal>=3:
                    stop='thermal_pause'
                    break
                if progress_callback:
                    progress_callback(i,len(ORDER),{'idle':'Schermo acceso, in attesa','allma':'Calcolo con ALLMA',
                                                    'isolated':'Stesse richieste con Qwen isolato'}[arm])
                start=time.monotonic()
                deadline=start+PHASE_SECONDS
                row={'arm':arm,'start':start,'end':deadline,'turns':[]}
                self.summary['blocks'].append(row)
                if arm!='idle':
                    for index,offset in enumerate(SLOTS):
                        self.cancel_event.wait(max(0,start+offset-time.monotonic()))
                        if self.cancel_event.is_set() or time.monotonic()>=deadline:
                            break
                        try:
                            row['turns'].append(self._run_trial(arm,index,i,deadline))
                        except GenerationCancelled:
                            break
                self.cancel_event.wait(max(0,deadline-time.monotonic()))
                row['energy']=energy_window(self.summary['samples'],start,deadline)
                row['matched']=(arm=='idle' or len(row['turns'])==len(CASES)
                                and all(t['native']==(arm=='isolated') for t in row['turns']))
                self._save()
        except Exception as error:
            stop='error:'+type(error).__name__
            raise
        finally:
            stop_sampler.set()
            if sampler is not None:
                sampler.join(2)
            if self.cancel_event.is_set() and stop=='completed':
                stop='interrupted'
            self.summary.update(phase='finished',stop_reason=stop)
            self.manifest={'stop_reason':stop,'cancelled':stop!='completed'}
            try:
                self._save()
            finally:
                with source._lock:
                    source._benchmark_active=False
                    source._user_active.clear()

    def close(self):
        self.cancel_event.set()
        self.model.close()
