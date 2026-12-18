const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const source = fs.readFileSync('assets/web/script_v24.js','utf8');
const block = source.slice(source.indexOf('window.modelUI = {'), source.indexOf('// Populate the composer immediately'));

class Element {
    constructor(id = '') {
        this.id = id;
        this.dataset = {};
        this.attributes = {};
        this.children = [];
        this.value = '';
        this.hidden = true;
        this.disabled = false;
        this.textContent = '';
    }
    append(...children) {
        for (const child of children) {
            if (child.parentElement) child.parentElement.children = child.parentElement.children.filter(item => item !== child);
            child.parentElement = this;
            this.children.push(child);
        }
    }
    replaceChildren(...children) { this.children = []; this.append(...children); }
    setAttribute(name, value) { this.attributes[name] = value; }
    removeAttribute(name) { delete this.attributes[name]; }
}

const nodes = {};
const document = {
    getElementById(id) { return nodes[id] ||= new Element(id); },
    createElement() { return new Element(); }
};
const calls = [];
const window = {
    pyBridge:{postMessage(text) { calls.push(JSON.parse(text)); }},
    appNav:{go(route) { calls.push(route); }}
};
vm.runInNewContext(block, {window, document});
const ui = window.modelUI;
const label = () => nodes['composer-model-name'].textContent;
const qwen = {key:'qwen', name:'Qwen 3.5 · 2B', short_name:'Qwen 3.5', backend:'opencl', backend_preference:'auto'};
const gemma = {key:'gemma', name:'Gemma 3 · 1B', short_name:'Gemma 3', backend:'cpu', backend_preference:'cpu'};
const models = [
    {...qwen, available:true, verified:true, size_bytes:1280000000, modalities:'Testo e foto', quantization:'Q4'},
    {...gemma, available:true, verified:true, size_bytes:806000000, modalities:'Testo', quantization:'Q4'},
    {key:'lfm', name:'LFM3', engine_supported:false, engine_requirement:'Richiede un nuovo motore', size_bytes:1100000000}
];

ui.refresh();
const firstList = calls.at(-1).request;
ui.update({phase:'ready', request:firstList, models, active_model:null, selection_required:true,
    selection_message:'Scegli un modello locale.'});
assert.equal(nodes['model-status'].textContent,'Scegli un modello locale.');
assert.equal(nodes['model-apply'].hidden,false);
assert.equal(calls.filter(action => action === 'settings/model').length,1);
assert.equal(label(),'Modelli');

ui.refresh();
ui.update({phase:'ready', request:calls.at(-1).request, models, active_model:null, selection_required:true});
assert.equal(calls.filter(action => action === 'settings/model').length,1);
ui.refresh();
const pendingList = calls.at(-1).request;
ui.apply();
const applyRequest = calls.at(-1).request;
assert.equal(calls.at(-1).action,'apply_model');
assert.equal(calls.at(-1).key,'qwen');
ui.update({phase:'loading', request:applyRequest});
ui.update({phase:'ready', request:pendingList, models, selection_required:true});
assert.equal(ui.busy,true);
assert.equal(ui.rows.every(row => row.button.disabled),true);
assert.equal(nodes['model-status'].textContent,'Attivo il modello…');
ui.update({phase:'ready', request:applyRequest, models, active_model:qwen});
assert.equal(label(),'Qwen 3.5');
assert.equal(ui.busy,false);
assert.equal(nodes['model-controls'].hidden,true);
assert.equal(ui.recoveryShown,false);
assert.equal(ui.rows[0].state.textContent,'In uso');
assert.equal(ui.rows[2].state.textContent,'Richiede aggiornamento');

ui.show('lfm');
assert.equal(nodes['model-apply'].hidden,true);
assert.match(nodes['model-details'].textContent,/Richiede un nuovo motore/);
ui.show('gemma');
assert.equal(nodes['model-apply'].hidden,false);
assert.equal(label(),'Qwen 3.5');
ui.apply();
const gemmaRequest = calls.at(-1).request;
ui.update({phase:'loading', request:gemmaRequest});
assert.equal(label(),'Qwen 3.5');
ui.updateActive(gemma);
assert.equal(label(),'Gemma 3');
ui.update({phase:'ready', request:gemmaRequest, models, active_model:gemma});
ui.update({phase:'ready', request:applyRequest, models, active_model:qwen});
assert.equal(label(),'Gemma 3');
assert.equal(nodes['model-current-name'].textContent,'Gemma 3 · 1B');
assert.equal(ui.rows[1].state.textContent,'In uso');
ui.show('gemma');
assert.equal(nodes['model-delete'].hidden,true);
assert.equal(nodes['model-backend'].value,'cpu');

ui.refreshActive();
assert.equal(calls.at(-1).action,'active_model');
ui.updateActive(null);
assert.equal(label(),'Modelli');
assert.equal(nodes['model-current-name'].textContent,'Nessun modello attivo');
ui.updateActive(null, true);
assert.equal(label(),'ALLMA Core');
assert.equal(nodes['model-current-name'].textContent,'ALLMA Core');
assert.equal(nodes['model-core-only'].hidden,true);
