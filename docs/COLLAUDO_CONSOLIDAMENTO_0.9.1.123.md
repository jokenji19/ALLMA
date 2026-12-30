# Consolidamento di ALLMA 0.9.1.123

Candidata Android arm64, versione numerica 102721. Riferimento per le misure del dialogo sul Galaxy S25 Ultra con Qwen 3.5 2B Q4_K_M, OpenCL e temperatura di campionamento 0,6. La base locale contiene modifiche al dialogo successive alla pubblicazione della 0.9.1.122.

## Sei interventi

| Ambito | Cambiamento | Limite da ricordare |
|---|---|---|
| Memoria | La cronologia, il profilo, la ricerca e l’apprendimento differito condividono i controlli sulla provenienza. Il vecchio salvataggio dei messaggi ignora le istruzioni generate per modificare il profilo. Le nuove copie automatiche Android sono cifrate. | Un messaggio attribuito correttamente può contenere informazioni false. Database attivo e vecchie copie private restano nel formato precedente. |
| Core | La preparazione del contesto passa per `turn_context.py`. La verifica della prima risposta e delle revisioni passa per `candidate_review.py`. | Il coordinatore principale rimane grande. Nessuna modifica alle quote per il ragionamento. |
| Significato | Le domande su una persona condividono il riconoscimento del riferimento. Un argomento pertinente può essere ambiguo. Solo un riferimento univoco può vincolare la verifica. | Le intenzioni di terzi e il discorso riportato possono ancora essere fraintesi. |
| Avvio | Il codice è generato da un elenco esplicito, senza archivio incorporato nel sorgente. Avvio e servizio verificano i file nella stessa cartella privata. | Il controllo dei file ha un costo anche quando non è necessaria una nuova estrazione. |
| Distribuzione | README, specifica e manifesto devono concordare. La verifica del pacchetto controlla versione, avvio, contenuti e componenti nativi. | Il controllo statico delle dipendenze non rileva tutti gli import dinamici. |
| Prove inedite | Il generatore estrae varianti dopo aver fissato le impronte del programma. I criteri restano separati dai messaggi. | Si tratta di combinazioni nuove di situazioni note. Un campione di 24 turni non misura la comprensione generale. |

## Risultati della serie principale

| Indicatore | Base locale | Candidata |
|---|---:|---:|
| Turni con stato completato | 72/75 | 69/75 |
| Bloccati per attribuzione | 2 | 4 |
| Testi interrotti | 1 | 2 |
| Corretti alla lettura manuale | 15 | 16 |
| Parziali | 27 | 26 |
| Errati o assenti | 33 | 33 |

La valutazione manuale è di un solo revisore. Le due serie hanno usato le stesse domande in conversazioni separate con temperature del dispositivo diverse. Le risposte generate variano. Il controllo finale applicato agli stessi 194 candidati sintetici prima e dopo la separazione ha prodotto gli stessi esiti, incluse 15 contestazioni sul soggetto.

Sul Galaxy, quattro risposte sono state scartate per un conflitto di persona e la politica energetica ha impedito un’altra generazione. Android riportava il livello termico 2. Altre due risposte hanno raggiunto il limite. Non è stato modificato il controllo energetico. Questo campione non dimostra un miglioramento generale della conversazione.

Nelle 12 conversazioni aggiuntive, 21 turni su 24 si sono conclusi. La lettura manuale ha classificato 8 risposte corrette, 6 parziali e 10 errate o assenti. Entrambe le inversioni del prestito e le due correzioni di luogo sono state risolte correttamente nelle domande finali. Una domanda sul significato di un gesto ha prodotto un commento interno e una risposta incompleta.

## Riproduzione

Preparare le sorgenti come descritto nella [guida Android](../README_ANDROID.md). Per una nuova serie usare una cartella vuota separata dal pacchetto.

```bash
python3 pack_brain.py
python3 tools/heldout_dialogues.py /tmp/allma-dialogues-123
```

Usare solo `inediti.json` per l’invio in chat. Ogni gruppo parte in una nuova conversazione. Conservare `criteri.json` per il punteggio e per riprodurre le combinazioni con `--seed`. Raccogliere al primo passaggio tutte le interruzioni e i blocchi. Le riprove vanno conteggiate a parte.

Le regressioni locali hanno superato 4.896 test. Della suite storica 264 test sono passati e 15 sono stati saltati per risorse o interfacce assenti. Il controllo delle dipendenze nel pacchetto segnala un riferimento storico a `allma_model.data.vocabulary_data` da `core/vocabulary.py`. Non risulta raggiungibile dagli ingressi principali analizzati. Non rimuovere moduli sulla sola base del grafo statico.

## Velocità e ragionamento

La prima serie ha dato 5,55 → 3,91 secondi al primo testo su 71 coppie con testo visibile, incluse alcune risposte interrotte. La base aveva il telefono più caldo. Solo quattro coppie di questa serie rispettano i criteri termici e di ragionamento del confronto ravvicinato.

Per ridurre l’effetto dell’ordine sono state provate le stesse 20 domande prima sulla base A, poi sulla candidata B e infine di nuovo sulla base C. Ogni riga confronta le mediane delle risposte completate da entrambe le versioni con uguale livello termico Android, temperatura della batteria entro 0,6 °C, stessa quota di ragionamento e stessa origine della quota. La candidata B è condivisa tra le due righe.

| Base usata | Coppie | Primo testo sulla base | Primo testo su B | Differenza | Completamento dalla base a B |
|---|---:|---:|---:|---:|---:|
| A, prima di B | 9 | 3,644 s | 3,785 s | +3,88 % | 3,677 → 3,836 s |
| C, dopo B | 13 | 3,512 s | 3,466 s | -1,31 % | 3,545 → 3,507 s |

La lunghezza delle risposte può cambiare anche ripetendo le stesse domande. I campioni sono piccoli e non dimostrano parità di prestazioni. Le regole di generazione e i limiti del ragionamento sono rimasti invariati. Nei 75 turni la mediana dei token usati per il ragionamento è passata da 64 a 67. La quota dinamica è salita in 31 casi, è rimasta uguale in 38 ed è scesa in 6. La fase di ragionamento ha raggiunto il limite per lunghezza o la chiusura a fine frase in tutti i turni di entrambe le serie. Questo è distinto dalle interruzioni del testo mostrato.

## Verifiche complementari

In totale sono stati registrati 248 turni di chat, incluse ripetizioni e riprove. Nessuna sequenza di cinque zeri, nove segni identici o marcatori espliciti del ragionamento è stata rilevata. Il controllo non rileva tutti i commenti interni in linguaggio naturale. Dei nove casi bloccati o interrotti, sette hanno prodotto una risposta completa alla riprova. Restano un’interruzione sul consiglio per il colloquio e un blocco su chi fosse preoccupato. Anche fra le risposte completate si osservano scambi di persona.

- Su un archivio simulato con 288 messaggi, un secondo utente e una conversazione distinta sono stati recuperati correttamente i tre dettagli richiesti, compresa l’alternativa in caso di pioggia.
- Le prove sul Galaxy hanno coperto la revoca dall’indice, la riapertura dello storico, una copia locale cifrata, l’esportazione con password e il ripristino di un database sintetico.
- Sei richieste separate hanno verificato Percorsi, la conferma di un importo, lo scarto di una nota, la pausa e la ripresa. Sono stati usati un’immagine sintetica e un comando già trascritto. La lettura del prezzo ha richiesto 11,39 s, l’analisi delle note 8,67 s al primo testo. Le due operazioni dirette sui prezzi sono rimaste sotto 0,26 s.
- Il collaudo ha usato il contenitore Android già installato con una sessione isolata, una vista della chat strumentata e dati sintetici. Il pacchetto di debug è stato assemblato riutilizzando i componenti nativi della 0.9.1.122 e controllato separatamente. L’installazione completa della candidata e la compilazione nativa da zero restano da verificare.
- La verifica locale del caricatore estratto dall’APK ha controllato 439 file, cinque attivazioni concorrenti, il riuso e la riparazione della cartella di prova. Il codice dell’applicazione è separato dagli archivi personali.

La candidata rimane in prova finché gli errori di consegna e la variabilità del dialogo non sono risolti.

## Verifica successiva della consegna dei messaggi

Il 30 dicembre 2026 la serie completa è stata rigenerata sul Galaxy S25 Ultra. I 248 turni comprendono 102 identificativi distinti, ripetizioni intenzionali e tre domande con 288 messaggi intermedi. La base storica riunisce la base locale, la prima candidata .123 e le riprove. La prova applica lo stesso ordine e gli stessi messaggi a Qwen 3.5 2B su OpenCL, campionamento 0,6. La rete è rimasta disponibile. I risultati dipendono anche dal campionamento e dalle condizioni del telefono.

| Serie | Turni | Consegnati | Bloccati | Interrotti |
|---|---:|---:|---:|---:|
| Storica | 248 | 228 | 13 | 7 |
| Prima revisione della consegna | 248 | 238 | 8 | 2 |
| Revisione intermedia | 64 | 57 | 6 | 1 |

Il testo deve essere visibile e avere stato finale positivo per contare come consegnato. Diciannove dei venti errori storici sono rientrati e nove altri turni hanno fallito. Nella serie completa sette blocchi riguardano il soggetto e uno un’affermazione personale non verificata. Le due interruzioni riguardano domande su un gesto. Una consegna riuscita non garantisce comprensione. Sono emersi scambi di persona, errori sull’ironia e un luogo di incontro recuperato in modo incompleto.

La prima revisione mantiene la persona originale nel canale utente. Distingue i fatti dalle domande, le richieste di ascolto dai consigli e la ricerca di un soggetto univoco dalle domande aperte. I controlli finali restano attivi. Le risposte brevi distinguono il saluto dall’inizio del contenuto e riconoscono i titoli del paragrafo successivo. Sui percorsi a quota fissa, i token inutilizzati diventano disponibili per la risposta soltanto in caso di fine spontanea della fase di ragionamento. Nella serie completa non si è verificata una fine spontanea. In 167 casi la fase ha raggiunto il limite e in 81 è terminata a fine frase dopo la quota base. La mediana dei token usati passa da 64 a 67. La quota effettiva è aumentata in 59 turni, è rimasta uguale in 181 ed è diminuita di otto token in otto turni per il margine facoltativo. Le quote di base restano invariate.

Dopo i 248 turni, la revisione intermedia separa con virgolette i racconti personali diretti, verifica la risposta prima di mostrarla nelle richieste di compagnia e distingue le domande semplici sulla chat vuota. Per i gesti, il fatto osservato e la domanda vengono presentati in ordine senza titoli da ripetere. Le riprove aggiuntive sono separate dai 248 risultati.

| Campione | Coppie | Primo testo | Variazione | Testo completo |
|---|---:|---:|---:|---:|
| Consegne complete in entrambe le versioni | 219 | 4,18 s → 4,01 s | -4,0% | 4,43 s → 4,18 s |
| Confrontabili | 110 | 3,92 s → 4,10 s | +4,6% | 4,02 s → 4,23 s |
| Anche stessi limiti e token in ingresso | 56 | 3,92 s → 4,04 s | +2,9% | 4,01 s → 4,20 s |
| Controllo ravvicinato sulla revisione intermedia | 14 | 4,00 s → 4,08 s | +2,2% | 4,24 s → 4,12 s |

Nel controllo ravvicinato, il codice della .123 iniziale ha consegnato 20 risposte su 26, quello intermedio 21 su 26. La seconda parte del controllo è già compresa nelle riprove aggiuntive. Questi campioni non devono essere sommati.

La candidata finale ha rimosso le virgolette aggiunte ai racconti, che favorivano risposte copiate. Per le richieste di compagnia rimane la verifica prima della consegna. L’ultima prova mirata del codice dell’APK ha registrato 14 consegne complete, 0 blocchi e 0 interruzioni su 14 turni. Il campione è separato dai precedenti. Comprende tutti e cinque i messaggi distinti che nella serie principale attivavano la richiesta di compagnia, una domanda locale o l’interpretazione di un gesto. La mediana al primo testo è di 4,88 s. Non è un confronto controllato di velocità. Il modello ha ancora inventato che la scatola non fosse stata trovata e ha poi spostato il racconto sulla prima persona.

Il primo testo si misura dall’invio al fotogramma visibile. Il confronto ravvicinato e quello a condizioni simili considerano solo le risposte completate da entrambe le versioni, con stesso livello termico Android, temperatura batteria entro 0,6 °C, uguale quota e origine del limite di ragionamento. Sono mediane osservate. Una differenza tra mediane non isola l’effetto del codice.

La sessione di test ha caricato il codice candidato con strumentazione della chat e archivi sintetici isolati. Il telefono è tornato alla versione installata. Il pacchetto di prova usa la base Android già compilata della .122 e il codice aggiornato .123. Firma, allineamento e caricamento dei 439 file sono stati controllati separatamente. La revisione finale ha superato 4.954 test di regressione locali. Restano da verificare la compilazione nativa da zero, l’installazione persistente dell’APK e un nuovo ciclo completo sul codice delle ultime riprove.
