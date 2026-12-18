# Dalla comprensione all’apprendimento autonomo di ALLMA

L’obiettivo di lungo periodo è permettere ad ALLMA di acquisire competenze dalle esperienze e riutilizzarle con continuità. Un modello linguistico può fornire esempi e proporre interpretazioni. ALLMA deve progressivamente saper riconoscere una situazione, applicare una competenza già verificata e rivederla quando emergono prove contrarie, anche se il modello viene rimosso.

## Stato attuale

Le nuove regole di interpretazione e di calcolo vengono introdotte attraverso gli aggiornamenti software. I successi nei test misurano il ragionamento in esecuzione e, quando la prova esclude Qwen, l’indipendenza di queste capacità dal modello conversazionale. Le misure dell’apprendimento autonomo richiedono esperimenti distinti su competenze acquisite dopo l’installazione.

## Prima fase

- Rappresentare premesse, riferimenti, operazioni e scopo della domanda collegandoli al testo di origine.
- Riconoscere parafrasi equivalenti e distinguere formulazioni vicine che cambiano la conclusione, comprese negazione, sottoinsiemi, unità e incertezza.
- Chiedere il dato rilevante quando l’interpretazione è incompleta. Tenere separati dati mancanti e premesse incompatibili.
- Misurare correttezza, copertura e conclusioni errate dichiarate come certe su quesiti inediti. Ripetere i test con Qwen disattivato.

## Fase di acquisizione da esperienze

1. Registrare osservazioni, dichiarazioni, risultati verificati e proposte del modello con provenienza distinta.
2. Individuare una relazione ricorrente e formulare una regola candidata con condizioni, limiti ed esempi.
3. Verificare la regola su nuovi esempi e controesempi mantenendo la versione precedente disponibile.
4. Consolidare le competenze che superano la verifica, conservando prove, ambito e versione.
5. Applicare una competenza consolidata a una situazione nuova, anche dopo un riavvio e con Qwen disattivato.
6. Rivedere o ritirare la regola quando nuove osservazioni contraddicono le prove a suo favore.

Il passaggio chiave è dimostrare che una competenza assente all’inizio viene acquisita tramite esperienze, si trasferisce a nuovi casi e può essere corretta in seguito. Il linguaggio fa parte dello stesso traguardo. Il collaudo dovrà distinguere il riconoscimento di parole o esempi già incontrati dalla comprensione di relazioni espresse con lessico nuovo.

## Sequenza proposta per le versioni

| Versione | Obiettivo | Verifica prevista |
| --- | --- | --- |
| 0.9.1.86 | Consolidamento della comprensione semantica | Ripetere i casi falliti e verificare varianti, provenienza e domande con dati mancanti |
| 0.9.1.87 | Archivio sperimentale delle esperienze | Persistenza con origine, correzioni e separazione dei dati dal profilo reale |
| 0.9.1.88 | Formazione e verifica delle regole candidate | Generare più ipotesi e scartare quelle incompatibili con i controesempi |
| 0.9.1.89 | Prima acquisizione in laboratorio | Dimostrare assenza iniziale e applicazione a casi inediti con codice congelato |
| 0.9.1.90 | Persistenza, generalizzazione e revisione | Riavviare senza Qwen, provare nuove formulazioni e aggiornare lo stato davanti a prove contrarie |
| 0.9.1.91 | Parafrasi e sostituzione verificata | Confrontare le letture con la 0.9.1.90 e riusare una regola sostitutiva dopo un riavvio |
| 0.9.1.92 | Chat sperimentale e provenienza | Applicare la competenza su più turni mantenendo separati moduli, correzioni e dati mancanti |
| 0.9.1.93 | Composizione dei passaggi quantitativi | Collegare operazioni e basi percentuali, poi ricalcolare dopo una correzione |
| 0.9.1.94 | Acquisizione di una procedura | Distinguerne ordine e base dagli esempi, riusarla su valori nuovi e sospenderla davanti a un controesempio |
| 0.9.1.95 | Procedura condizionale nella chat | Imparare il terzo passaggio e la sua soglia, poi richiamare la procedura verificata per nome |
| 0.9.1.96 | Richiamo automatico dalla chat | Riconoscere operazioni e condizioni dichiarate e riusare una procedura verificata compatibile |
| 0.9.1.97 | Apprendimento per composizione | Verificare Orion da zero e con Aster, poi provare il blocco se la revisione di Aster non è più attiva |
| 0.9.1.98 | Richiamo di Orion dalla descrizione | Riconoscere la sequenza con condizione e impedire il riuso se Aster è sospeso |
| 0.9.1.99 | Riverifica dopo la correzione di Aster | Attivare la nuova revisione di Orion solo dopo nuove prove compatibili |
| 0.9.1.100 | Ricerca di un’alternativa a Orion | Considerare altre condizioni e attivare una candidata unica solo dopo una verifica indipendente |
| 0.9.1.101 | Prove che distinguono le alternative | Cercare un riscontro mirato finché resta una candidata da confermare |
| 0.9.1.102 | Verifica persistente nella chat | Chiedere il dato mancante e riprendere la stessa verifica anche da una nuova chat |
| 0.9.1.103 | Regole qualitative in chat | Distinguere, confermare e riusare regole su attributi presenti o assenti |
| 0.9.1.104 | Regole con attributi e soglie in chat | Imparare e verificare una condizione composta da un attributo e da una misura |
| 0.9.1.105 | Regole con più condizioni | Imparare e verificare l’effetto congiunto di più attributi e soglie |
| 0.9.1.106 | Regole con condizioni raggruppate | Distinguere, confermare e riusare formule che combinano «e» e «o» |
| 0.9.1.107 | Regole con due gruppi | Imparare e verificare due gruppi di condizioni, anche con soglie |
| 0.9.1.108 | Domande che preservano i casi di conferma | Distinguere le ipotesi e lasciare casi nuovi positivi e negativi per la verifica |
| 0.9.1.109 | Pianificazione di più domande | Simulare i percorsi dopo «sì» e «no» e confrontare le possibilità di conferma |
| 0.9.1.110 | Confronto tra sequenze | Proteggere le conferme e chiarire il ruolo di un attributo quando servono altre informazioni |

## Archivio sperimentale 0.9.1.87

Il [laboratorio](../tools/experience_lab.py) è un programma locale autonomo con un archivio SQLite dedicato. Fa parte degli strumenti di sviluppo. Le conversazioni, la memoria e il motore dell’app restano fuori dal suo percorso. Ogni registrazione riporta un tipo di fonte e un riferimento alla sua origine.

| Evento | Dati conservati |
| --- | --- |
| Stimolo | Testo originale e contesto facoltativo |
| Interpretazione | Conclusione, autore e relazioni collegate alle premesse |
| Esito | Azione, risultato osservato e interpretazione a cui si riferisce |
| Evidenza | Contenuto del riscontro con la sua provenienza |
| Verifica | Interpretazione esaminata, esito, motivazione e riscontri citati |
| Correzione | Nuova interpretazione collegata alla precedente con una motivazione |

Una correzione parte in attesa di verifica. Il resoconto conserva sia la versione precedente sia quella corrente, con le rispettive verifiche. Se le verifiche di una stessa versione si contraddicono, l’interpretazione risulta contestata. Un esito conclusivo richiede evidenza registrata con un’origine distinta da quella dell’interpretazione e di tipo compatibile con un riscontro. La provenienza è dichiarata da chi fornisce i dati. Dimostrare la veridicità delle evidenze è compito dell’esperimento.

L’importazione avviene in una sola transazione. Ripetere lo stesso lotto lascia intatto il diario e un identificatore con contenuto diverso viene rifiutato. L’archivio può essere inizializzato in una directory nuova e si può rileggere in un processo successivo. Lo schema è versionato.

### Riprodurre il collaudo

Ogni invocazione avvia un processo indipendente. L’[esempio sintetico](../tools/experience_lab_demo.json) registra una conclusione errata, un riscontro e una correzione verificata. Gli eventi sono forniti al laboratorio per dimostrare la conservazione del percorso.

```sh
lab_dir="$(mktemp -d)/archivio"
python3 tools/experience_lab.py --archive "$lab_dir" init
python3 tools/experience_lab.py --archive "$lab_dir" append tools/experience_lab_demo.json
python3 tools/experience_lab.py --archive "$lab_dir" show gettoni
```

Il riepilogo deve mostrare `prima-lettura` come storica con esito `error` e `correzione` come corrente con esito `success`. La sequenza include entrambe le versioni, i riscontri e la fonte di ogni evento. Un’ulteriore importazione dello stesso esempio aggiunge zero eventi.

## Formazione e verifica delle candidate 0.9.1.88

Il [motore sperimentale](../tools/experience_rules.py) legge in sola lettura le relazioni delle interpretazioni correnti con esito di verifica positivo. Costruisce esempi con il valore vero o falso della relazione cercata e con gli attributi osservati sullo stesso soggetto. Ogni esempio rimanda alle interpretazioni, alle premesse, alle verifiche e alle fonti. I casi incompleti, non verificati o contestati sono elencati con il motivo dell’esclusione.

Il valutatore sceglie fino a otto attributi osservabili prima dell’esito e il nome della relazione da spiegare. Il motore genera condizioni su uno o due attributi, collegate da «e» oppure «o». La formazione richiede almeno due configurazioni distinte per esito. Quando più regole spiegano gli esempi, propone configurazioni su cui darebbero risposte diverse.

La verifica usa un secondo archivio. Una configurazione già vista con lo stesso esito non conta come nuova conferma. Un riscontro contrario resta visibile anche se riguarda una configurazione nota. Per ottenere una candidata verificata serve una sola regola compatibile e almeno due configurazioni nuove per ciascun esito. Il risultato rimane un rapporto del laboratorio, con i controesempi e l’impronta delle ipotesi prima della verifica.

```sh
python3 -m tools.experience_rules --archive archivio-formazione propose \
  --target relazione --attributes colore_attivo serratura_attiva opaco ruvido > candidate.json
python3 -m tools.experience_rules --archive archivio-verifica verify candidate.json
```

Le due directory contengono archivi creati tramite il laboratorio 0.9.1.87. Il bersaglio e gli attributi sono predicati con valore booleano registrati sullo stesso soggetto. Una condizione assente è un dato mancante. L’esito descrive la copertura di questa famiglia di ipotesi su esempi strutturati. La comprensione della relazione in testo libero e il consolidamento persistente rientrano nelle fasi successive.

## Esperimento dall’app 0.9.1.89

Da **Impostazioni → Laboratorio → Avvia esperimento**, ALLMA legge frasi italiane controllate con cinque stati binari per oggetto. A ogni avvio il valutatore sintetico estrae una parola e una condizione con due attributi. Il motore delle ipotesi riceve gli esempi e il risultato osservato per ciascuno. La condizione estratta è usata dal valutatore per costruire le schede.

Il laboratorio controlla l’archivio vuoto, forma le ipotesi su quattro esempi e le confronta con otto configurazioni in un secondo archivio. Infine prova la candidata su quattro frasi nuove, prive della risposta, e confronta le previsioni con gli esiti attesi. La schermata mostra le frasi, le alternative, i controesempi e il risultato. L’ultima prova, con la provenienza e gli eventi di entrambi gli archivi, viene salvata in uno spazio privato dedicato.

La prova usa dati sintetici e gira localmente a modello conversazionale escluso. Il risultato misura la comprensione della grammatica controllata e la scelta della regola fra le condizioni previste. Il reimpiego di una competenza consolidata nelle chat e la sua revisione restano verifiche successive.

## Competenza riutilizzabile 0.9.1.90

Il Laboratorio salva in un archivio SQLite dedicato la candidata che resta sola dopo la verifica e supera la prova su frasi inedite. Ogni competenza riporta l’esperimento, la regola, gli attributi richiesti, l’impronta delle ipotesi e le evidenze con la loro origine. La previsione legge la regola salvata e gli attributi della frase. Un archivio vuoto, una frase fuori ambito o una competenza sospesa producono un’astensione.

**Prova il riuso** esegue quattro configurazioni assenti dalla formazione, dalla verifica e dalla prima prova su frasi nuove. Il confronto include un archivio vuoto e il richiamo esatto degli esempi già registrati. Per verificare la persistenza si può chiudere il processo, riaprire ALLMA e lanciare il riuso dall’ultimo esperimento salvato.

**Simula controesempio** mostra due passaggi. Una segnalazione non confermata lascia attiva la competenza. Un’osservazione sintetica verificata, con esito contrario alla previsione, la sospende in una nuova revisione e conserva la regola iniziale con le sue evidenze. Il riesame riguarda la singola competenza. La successiva prova di riuso mostra l’astensione. La riattivazione con una regola riveduta richiede un protocollo di verifica successivo.

## Parafrasi e sostituzione 0.9.1.91

La lettura copre descrizioni italiane con più frasi, ordine variabile, negazioni esplicite, schede di attributi e alcune parole equivalenti. Per una previsione servono tutti gli attributi del dominio sullo stesso oggetto. Qualificazioni incerte, stati incompatibili e frasi fuori ambito richiedono un’astensione.

Dopo **Simula controesempio** si può aprire **Verifica sostituzione**. Il valutatore sintetico produce due archivi nuovi per il significato modificato. La sostituzione richiede una sola candidata compatibile e una conferma separata di ogni caso che ha smentito la regola precedente. La nuova versione entra in uso solo se supera questi controlli. La precedente conserva la sospensione e la provenienza delle prove. Gli archivi della 0.9.1.90 sono leggibili e vengono aggiornati alla prima scrittura.

Su 30 descrizioni da interpretare, fissate prima della modifica, la lettura esatta è salita da 6 a 28. I 24 casi previsti di astensione sono stati rispettati da entrambe le versioni. Il campione riguarda il linguaggio italiano del laboratorio. La comprensione del dialogo libero va misurata con un corpus separato.

## Chat del Laboratorio 0.9.1.92

Dopo un esperimento completato, **Impostazioni → Laboratorio → Prova in chat** usa la competenza verificata dello studio corrente. Si può descrivere un modulo, aggiungere una premessa in un turno successivo o sostituire un dato con «Mi correggo». Un contrasto senza correzione esplicita richiede un chiarimento. Cambiare modulo seleziona un altro insieme di premesse.

Una condizione falsa basta a escludere una regola con «e». Una condizione vera basta a confermare una regola con «o». Negli altri casi, ALLMA chiede la premessa che manca. **Premesse usate** mostra il testo e il numero del turno da cui provengono i dati impiegati. La previsione usa la revisione corrente della regola e si astiene se la competenza è sospesa.

Il dialogo e gli stati dei moduli si conservano alla riapertura nello spazio privato del Laboratorio. **Azzera il dialogo di prova** cancella quegli stati e mantiene la competenza. Il dialogo sperimentale usa la grammatica italiana dei moduli e gira in locale. Conversazioni ordinarie, memoria personale e inferenza neurale restano fuori da questo flusso.

Il confronto usa un corpus fissato prima dell’implementazione. Sui 14 turni comuni la lettura locale ha risolto 8 domande decidibili su 8. Qwen isolato ne ha risolte 2. Quando una proposta di Qwen era obbligatoria e doveva concordare con le premesse lette localmente, il sistema si è astenuto in tutti gli 8 casi decidibili. Quest’ultima configurazione misura il costo della conferma obbligatoria sul campione. La chat dell’app usa il percorso locale.

## Composizione quantitativa 0.9.1.93

La chat ordinaria rappresenta una quantità iniziale e le variazioni successive nel motore delle premesse. Una percentuale può riferirsi al totale di partenza o al risultato del passaggio precedente. Quando le due basi sono diverse e quella giusta manca, la chat chiede quale usare. Una correzione esplicita ricalcola il totale e conserva le altre premesse, ciascuna con la sua provenienza. **Origine** mostra le frasi usate.

Il primo dominio comprende addizioni e sottrazioni con quantità fisse o percentuali applicate alla stessa unità, con formulazioni in italiano, inglese e spagnolo. Le stime e gli intervalli del valore iniziale mantengono il proprio grado di precisione.

## Apprendimento di una procedura 0.9.1.94

Da **Impostazioni → Laboratorio → Apprendi una procedura**, il valutatore sintetico estrae un metodo con un nuovo nome. ALLMA riceve esempi verificati con quantità iniziale, variazione fissa, percentuale ed esito. Lo spazio delle ipotesi comprende dodici combinazioni di addizione, sottrazione, ordine e base della percentuale.

Due esempi iniziali lasciano tre ipotesi compatibili. Il Laboratorio indica una nuova osservazione e chiede anche un risultato intermedio quando più sequenze producono lo stesso totale. La verifica usa due combinazioni distinte dagli esempi iniziali. Con una sola ipotesi compatibile, salva la procedura e le sue prove in un archivio dedicato.

**Prova il riuso** esegue quattro combinazioni di valori che non compaiono negli esempi o nelle verifiche. La previsione legge la procedura salvata e usa il motore quantitativo della chat. I controlli usano un archivio vuoto e il richiamo esatto degli esempi osservati. Il modulo permette di applicare la procedura attiva a valori scelti dall’utente.

**Simula controesempio** mostra una segnalazione in attesa di verifica e poi un riscontro sintetico verificato con esito divergente. La procedura viene sospesa in una nuova revisione che conserva le prove precedenti. Il riuso dopo la sospensione si astiene. L’esperimento riguarda una procedura di due passaggi e usa dati strutturati, un valutatore sintetico e il solo archivio del Laboratorio.

## Condizione e richiamo nella chat 0.9.1.95

**Avvia prova condizionale** aggiunge un terzo passaggio percentuale in base al saldo dopo i primi due. L’esperimento cerca il verso della variazione, la soglia e il tipo di confronto. I nuovi riscontri distinguono il comando quando il saldo è sotto soglia e quando è uguale o superiore. La procedura verificata mantiene le prove e lo stato nell’archivio privato del Laboratorio.

La chat ordinaria accetta un richiamo esplicito, per esempio «Applica Aster-… a 100 unità, quota fissa 20, percentuale 15%, percentuale condizionale 5%». I tre passaggi vengono eseguiti con il motore quantitativo locale. Se manca un parametro, ALLMA chiede quello mancante e riprende il calcolo nella stessa chat. **Origine** mostra il nome, la revisione e le schede di verifica. Un nome sconosciuto o una procedura in attesa di verifica o sospesa producono una risposta coerente con lo stato dell’archivio.

Il primo dominio resta una quantità iniziale con una variazione fissa, una percentuale e una sola condizione, scelta fra soglie note. Il collaudo Android usa un avvio di prova senza caricare il modello. La modalità diagnostica è monouso nelle build di debug.

## Richiamo automatico 0.9.1.96

La chat ricostruisce le due variazioni e l’eventuale terzo passaggio dal testo della richiesta. Cerca una procedura verificata con lo stesso ordine, verso delle operazioni e base delle percentuali. Quando è presente una condizione, confronta anche il tipo di confronto, la soglia e la base del terzo passaggio. I valori sono letti dalla richiesta corrente. **Origine** mostra quale procedura ha riconosciuto, la revisione e le schede di verifica.

Le richieste con riferimenti incerti, condizioni incomplete o caratteristiche differenti seguono il percorso ordinario. La sospensione aggiorna l’indice delle procedure nella stessa transazione dell’archivio. Le procedure attive e già verificate dalla 0.9.1.95 possono entrare nell’indice alla prima ricerca compatibile.

## Confronto Orion 0.9.1.97

**Confronta Orion** forma e verifica un Aster sintetico di due operazioni. Poi usa gli stessi esempi e controlli per imparare una procedura condizionale da zero e con Aster disponibile. La prima ricerca considera 192 procedure. La seconda richiama le due operazioni di Aster come un passo e considera 16 condizioni. Entrambe devono spiegare gli esiti e la misura intermedia. Ventiquattro casi tenuti da parte verificano esattezza del risultato, risultato intermedio e applicazione della condizione.

Il laboratorio alterna l’ordine delle misure dopo avere eseguito entrambi i percorsi una prima volta. Il tempo mostrato include ricerca e verifica di Orion. La formazione iniziale di Aster viene misurata a parte. Orion conserva nome e revisione della dipendenza ed è richiamabile per nome in chat. La sospensione di Aster rende Orion indisponibile, anche dopo la riapertura di ALLMA. Il richiamo per descrizione continua a usare le procedure già compatibili con quel percorso.

## Richiamo di Orion dalla descrizione 0.9.1.98

La chat confronta la sequenza descritta, compresa la condizione, con le procedure attive. Quando riconosce Orion, verifica la revisione di Aster e la usa per eseguire i primi passaggi. **Origine** mostra la procedura applicata e la revisione di Aster. Nell’archivio della 0.9.1.97 entrano nell’indice anche le composizioni già verificate che hanno ancora una dipendenza valida.

Sospendere Aster rimuove i richiami automatici degli Orion che ne dipendono nella stessa transazione. Prima di calcolare, ALLMA verifica di nuovo che la dipendenza sia disponibile e che la procedura coincida con la richiesta. Le altre procedure verificate rimangono utilizzabili. Un problema privo di una procedura compatibile passa alla normale gestione della chat.

## Correzione di Aster e riverifica di Orion 0.9.1.99

Dopo un controesempio verificato, il Laboratorio può correggere Aster con nuovi esempi. La correzione deve spiegare sia i nuovi controlli di Aster sia il controesempio che aveva causato la sospensione. Orion conserva la sua condizione e viene confrontato con otto nuovi riscontri, che includono entrambi i rami e il valore esattamente sulla soglia.

Se coincidono risultato intermedio, saldo, ramo e totale in tutti i casi, Orion adotta la nuova revisione di Aster. Se i riscontri sono incompatibili, Orion conserva il blocco e la correzione di Aster resta valida. Una sola transazione conserva i due esiti e aggiorna i richiami. Il Laboratorio offre due simulazioni, con esiti di Orion aggiornati oppure invariati, per provare entrambe le transizioni.

## Alternativa verificata 0.9.1.100

Se la condizione precedente di Orion fallisce, il Laboratorio valuta le altre 15 condizioni del dominio, mantenendo la revisione appena verificata di Aster. Gli otto riscontri della riverifica servono a selezionare le candidate. Solo una corrispondenza univoca consente di iniziare la conferma su altri otto riscontri, con valori e riferimenti diversi.

La conferma controlla risultato intermedio, saldo, ramo e totale. Se tutte le prove riescono, la revisione di Orion riceve la condizione alternativa e i riferimenti dei controlli, e torna richiamabile in chat. Una prova contraria, l’assenza di candidate o più candidate compatibili mantengono il blocco. Il Laboratorio mostra la ricerca e l’esito. **Origine** identifica l’alternativa confermata nei successivi richiami.

## Prove distintive 0.9.1.101

Quando più condizioni restano compatibili, ALLMA propone un valore per cui prevedono esiti diversi. Considera i saldi sulla soglia e un saldo sotto tutte le soglie. Sceglie la prova che lascia meno candidate nel caso meno favorevole. Un riscontro verificato permette di scartare le alternative in disaccordo. Se il riscontro manca o resta equivoco, Orion conserva il blocco.

Quando resta una sola candidata, partono otto prove indipendenti. I valori già usati per la distinzione sono esclusi dalla conferma. **Origine** conserva i riferimenti di entrambe le fasi. Il Laboratorio prova anche il caso con riscontri parziali e quello in cui una candidata unica viene smentita in conferma.

## Verifica nella chat normale 0.9.1.102

Dal Laboratorio si può passare alla chat con **«Riprendi la verifica di Orion-…»**. Quando manca un esito, ALLMA mostra il saldo e la percentuale del caso distintivo. Una risposta come **«Ottengo 100»** vale come osservazione dopo quella domanda nella stessa chat. Candidate, osservazioni e prossimo caso sono salvati per profilo. Se ALLMA si riapre in una nuova chat, **«Riprendi la verifica»** ripropone il caso salvato e collega le risposte alla nuova chat.

Si può avviare la verifica anche descrivendo due coppie di saldo ed esito. Nell’ambito supportato ALLMA ricava la percentuale intera, confronta le condizioni e chiede un nuovo esito solo se serve a distinguerle. Una candidata unica passa a otto controlli su valori nuovi. Un esito contrario impedisce l’attivazione. I risultati riportati dall’utente hanno questa provenienza in **Origine**. La regola appresa direttamente da saldi e risultati si richiama per nome, sul saldo e con la percentuale della prova.

## Regole qualitative nella chat normale 0.9.1.103

La verifica può iniziare con «Impara quando una scheda è archiviabile» seguito da un caso positivo e uno negativo con gli stessi quattro o cinque attributi espliciti. ALLMA considera condizioni su uno o due attributi, comprese congiunzioni, disgiunzioni e negazioni. Sceglie un nuovo caso che divide le ipotesi, poi usa il «Sì» o il «No» collegato alla domanda corrente per restringerle. Puoi usare «Riprendi la verifica» da una nuova chat.

Una candidata unica richiede quattro conferme su combinazioni ancora inutilizzate, due per ogni esito. Una risposta in conflitto mantiene la regola inattiva. Dopo l’attivazione puoi descrivere un caso nuovo con gli stessi attributi e chiedere l’esito. **Origine** collega la risposta alla regola appresa dai casi riportati in chat. La regola rimane associata al profilo, al tipo di caso e all’esito concordati.

## Regole con attributi e soglie nella chat normale 0.9.1.104

Due esempi con gli stessi attributi e una misura esplicita, come «una richiesta firmata con punteggio 150 è ammissibile», avviano lo stesso percorso di distinzione e conferma delle regole qualitative. ALLMA confronta ipotesi basate sugli attributi, sulla misura o sulla loro combinazione con «e» oppure «o». Le misure sono esatte, anche decimali. Le soglie candidate sono intere tra 0 e 200 per impostazione iniziale. Si può scegliere un altro intervallo, largo al massimo 200, con «Impara quando una richiesta è ammissibile con soglie da 90 a 110».

Per una regola mista ALLMA verifica anche due casi ai lati della soglia con gli stessi attributi e un cambio dell’attributo decisivo a misura fissa. I quattro riscontri nuovi, due per ogni esito, restano associati alla regola. Solo dopo le conferme può applicarla a un caso nuovo. Le condizioni con soglia usano la stessa rappresentazione delle altre regole apprese in chat e lo stesso archivio per profilo.

## Regole con più condizioni 0.9.1.105

Lo stesso motore può combinare fino a due attributi decisivi e due soglie con «e» oppure «o». Le misure si indicano come «con indice 100 e punteggio 108». Servono gli stessi campi nei due esempi e, con due misure, un intervallo di soglie intere largo al massimo 20. Si possono apprendere anche i due estremi di un intervallo su una sola misura quando si dichiara un intervallo di ricerca di quella larghezza.

Il motore cerca il caso che divide meglio le ipotesi e, quando ne resta una, verifica l’effetto di ogni condizione cambiando un solo dato per volta. Con quattro condizioni attive servono sei riscontri. La regola viene applicata ai casi successivi solo dopo il completamento delle prove. Le verifiche e le regole della versione precedente restano leggibili.

## Regole con condizioni raggruppate 0.9.1.106

Dagli stessi esempi della chat, ALLMA può confrontare condizioni della forma «A e (B o C)» e «A o (B e C)». Le tre condizioni possono usare attributi qualitativi o soglie su misure distinte. La conferma cerca coppie in cui cambia una sola condizione e si ottiene un esito diverso. Una regola contraddetta o priva dei nuovi riscontri necessari resta inattiva.

**Origine** mostra le parentesi della formula applicata e i riferimenti alle conferme. Il motore conserva le precedenti regole su più attributi e soglie attraverso la stessa rappresentazione.

## Regole con due gruppi 0.9.1.107

ALLMA può imparare dagli esempi «(A e B) o (C e D)» e «(A o B) e (C o D)» con quattro condizioni su dati distinti. Una o due condizioni possono essere soglie numeriche. Per esempio, un modulo è idoneo se è controllato e ha indice inferiore a 101, oppure se è firmato e ha punteggio almeno 104.

Il motore confronta le diverse coppie possibili e chiede l’esito di un caso che le distingue. La conferma usa riscontri nuovi, compresi casi che isolano la condizione sotto prova. Dopo l’attivazione, **Origine** mostra i due gruppi e i riferimenti alle conferme. Le regole con un solo gruppo salvate nella 0.9.1.106 sono leggibili dalla stessa rappresentazione.

## Scelta delle domande qualitative 0.9.1.108

Prima di chiedere un caso che distingue le ipotesi, ALLMA conta quanti casi nuovi di ciascun esito resterebbero per ogni candidata. Preferisce le domande che preservano la conferma per più candidate. A parità sceglie la domanda che divide più uniformemente le ipotesi. La candidata rimasta richiede almeno due nuovi riscontri positivi e due negativi prima dell’attivazione. Se i riscontri disponibili sono insufficienti, la regola resta inattiva.

Le regole con soglie possono usare misure decimali esatte e inedite per la verifica, perciò mantengono la scelta delle domande sul loro intervallo numerico.

## Pianificazione delle domande qualitative 0.9.1.109

ALLMA confronta domande alternative e simula per ciascuna la serie di domande dopo entrambi gli esiti possibili. Preferisce un percorso che aggiunge candidate verificabili e conserva quelle che il percorso iniziale poteva confermare. Ricalcola dopo ogni risposta effettiva. Le simulazioni guidano la scelta della domanda. La regola si attiva dopo le conferme dell’utente su almeno due casi positivi e due negativi mai usati nella distinzione. Se i casi disponibili sono insufficienti, la regola resta inattiva.

## Confronto tra sequenze 0.9.1.110

Per quattro attributi qualitativi, ALLMA simula entrambi gli esiti delle domande successive. Quando rimangono al massimo dodici ipotesi, confronta fino a due esempi alternativi per passaggio. Valuta prima quante ipotesi rischiano di perdere le conferme, poi quante domande sul ruolo degli attributi servono e infine la lunghezza dei percorsi.

Se gli esempi rischiano di esaurirsi, ALLMA può chiedere se cambiare un solo attributo, a parità di tutti gli altri, possa mai modificare l’esito. Un «sì» indica che esiste almeno una situazione in cui quel dato conta. Un «no» lo esclude dalla regola. Con «non so» o «solo esempi» si continua usando esclusivamente casi concreti. La risposta sul ruolo di un attributo ha una fonte separata e serve solo a distinguere le ipotesi.

L’attivazione richiede ancora una candidata unica e almeno due riscontri positivi e due negativi su combinazioni distinte, mai usate nella formazione. Fra i casi disponibili, ALLMA privilegia quelli in cui le ipotesi scartate grazie al chiarimento darebbero esiti diversi dalla candidata. Così un esempio concreto può smentire anche un’indicazione errata sul ruolo di un attributo. Una smentita in conferma blocca la regola. I risultati con il chiarimento e quelli ottenuti solo con esempi vanno misurati separatamente.

## Protocollo per la prima acquisizione

1. **Congelare il programma.** Registrare la versione e l’hash del codice del laboratorio. Avviarlo in un processo distinto, senza accesso alla rete o alle memorie personali, con un archivio sintetico proprio. Il Core stabile resta fuori dal percorso di scrittura del laboratorio.
2. **Scegliere una relazione dopo il congelamento.** Un valutatore sceglie una relazione con un nome inventato e definisce una chiave di verifica esterna al laboratorio. Il codice generale può rappresentare relazioni e condizioni. Il significato scelto non deve figurare nel codice, nelle risposte stabili o nello stato iniziale.
3. **Separare esperienza, verifica e prova finale.** Prima di fornire esempi, chiedere al laboratorio di interpretare la relazione e registrare i casi in cui si astiene. In seguito fornirgli esempi positivi, negativi e correzioni con provenienza identificabile. Riservare alcune combinazioni e parafrasi alla prova finale. Nessuna risposta della chiave finale deve entrare nell’archivio di apprendimento.
4. **Verificare prima di consolidare.** Conservare per ogni ipotesi ambito, prove a favore, controesempi ed esito della verifica. Le proposte di un eventuale modello insegnante hanno la provenienza di ipotesi. Verificare anche che il sistema sappia sospendere il giudizio quando più regole spiegano gli esempi disponibili.
5. **Provare la generalizzazione.** Riavviare il laboratorio con codice congelato e modello conversazionale assente. Confrontare le stesse domande in tre condizioni, con archivio vuoto, con sole esperienze e con competenze consolidate. Usare entità nuove, ordini diversi delle premesse, parafrasi e coppie in cui una parola cambia la conseguenza. Tracciare ogni inferenza alla versione della regola applicata.
6. **Provare la revisione.** Presentare prima un’osservazione ambigua e poi una prova contraria verificata. La prima deve rimanere distinta da una correzione confermata. La seconda deve sospendere la regola incompatibile o produrne una nuova versione dopo verifica. Ripetere almeno un caso vecchio e uno nuovo e controllare che le altre competenze restino utilizzabili.

Fissare prima di ogni prova le soglie per accuratezza, astensione e generalizzazione. Pubblicare conteggi distinti per risposte sostenute dalle prove, risposte errate, casi fuori copertura e richieste di chiarimento. Un successo su una relazione inventata dimostrerebbe l’acquisizione e il riuso nel dominio provato. La comprensione del linguaggio libero richiederà test con formulazioni ed esperienze più varie.
