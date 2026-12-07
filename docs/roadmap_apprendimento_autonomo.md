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

## Protocollo per la prima acquisizione

1. **Congelare il programma.** Registrare la versione e l’hash del codice del laboratorio. Avviarlo in un processo distinto, senza accesso alla rete o alle memorie personali, con un archivio sintetico proprio. Il Core stabile resta fuori dal percorso di scrittura del laboratorio.
2. **Scegliere una relazione dopo il congelamento.** Un valutatore sceglie una relazione con un nome inventato e definisce una chiave di verifica esterna al laboratorio. Il codice generale può rappresentare relazioni e condizioni. Il significato scelto non deve figurare nel codice, nelle risposte stabili o nello stato iniziale.
3. **Separare esperienza, verifica e prova finale.** Prima di fornire esempi, chiedere al laboratorio di interpretare la relazione e registrare i casi in cui si astiene. In seguito fornirgli esempi positivi, negativi e correzioni con provenienza identificabile. Riservare alcune combinazioni e parafrasi alla prova finale. Nessuna risposta della chiave finale deve entrare nell’archivio di apprendimento.
4. **Verificare prima di consolidare.** Conservare per ogni ipotesi ambito, prove a favore, controesempi ed esito della verifica. Le proposte di un eventuale modello insegnante hanno la provenienza di ipotesi. Verificare anche che il sistema sappia sospendere il giudizio quando più regole spiegano gli esempi disponibili.
5. **Provare la generalizzazione.** Riavviare il laboratorio con due soli input persistenti, il codice congelato e l’archivio delle competenze. Il modello conversazionale deve essere assente. Confrontare lo stesso programma con archivio vuoto e con archivio consolidato. Usare entità nuove, ordini diversi delle premesse, parafrasi e coppie in cui una parola cambia la conseguenza. Tracciare ogni inferenza alla versione della regola applicata.
6. **Provare la revisione.** Presentare prima un’osservazione ambigua e poi una prova contraria verificata. La prima deve rimanere distinta da una correzione confermata. La seconda deve sospendere la regola incompatibile o produrne una nuova versione dopo verifica. Ripetere almeno un caso vecchio e uno nuovo e controllare che le altre competenze restino utilizzabili.

Fissare prima di ogni prova le soglie per accuratezza, astensione e generalizzazione. Pubblicare conteggi distinti per risposte sostenute dalle prove, risposte errate, casi fuori copertura e richieste di chiarimento. Un successo su una relazione inventata dimostrerebbe l’acquisizione e il riuso nel dominio provato. La comprensione del linguaggio libero richiederà test con formulazioni ed esperienze più varie.
