# ALLMA 0.9.1.125 su Android

Questo rapporto descrive le prove iniziali della build ARM64 102723. Per i risultati del codice distribuito consulta il [collaudo finale della chat libera](COLLAUDO_CHAT_LIBERA.md).

Build di sviluppo ARM64 102723. La versione pubblicata di riferimento è la [0.9.1.124](COLLAUDO_DIALOGO_0.9.1.124.md). La [verifica su GitHub](https://github.com/jokenji19/ALLMA/actions/runs/53187306420) riguarda la correzione dei test su Python 3.11 in `main`, prima delle modifiche di dialogo della .125.

## Cambiamenti

- Il Core distingue chi dà, chi riceve e chi possiede un oggetto. Una correzione del luogo resta separata da un cambiamento di proprietà.
- Le domande e le ipotesi non bastano a confermare un fatto. Una corrispondenza tra le parole della domanda e una frase che esprime solo un desiderio non basta a scegliere una persona.
- Nei racconti brevi il Core può riportare al modello le frasi consecutive di chi scrive, tenendo fuori le supposizioni dell’assistente. Le richieste esplicite, le citazioni e i cambi di argomento hanno controlli distinti.
- Se il motore si ferma per lunghezza durante una verifica del verso di un prestito, è recuperabile una proposizione completa già generata e confermata dal racconto. Il limite del motore resta registrato. Una frase parziale, una direzione invertita o un proprietario ignoto non autorizzano il recupero.
- Il generatore `tools/heldout_dialogues.py` produce anche serie in cui cambiano i nomi, gli oggetti o la direzione di uno scambio. I criteri di valutazione restano separati dai messaggi.

Il Core usa ruoli, fatti e verifiche linguistiche in italiano e inglese. Non sono stati aggiunti un secondo modello, un catalogo di risposte o dipendenze da Qwen. La verifica può conservare solo la parte attestata di una risposta. Questo rende alcune risposte ripetitive. I parametri di ragionamento e i limiti di generazione restano invariati.

## Metodo

Galaxy S25 Ultra, Qwen 3.5 2B Q4_K_M locale, OpenCL, temperatura di generazione 0,6. La rete del telefono è rimasta invariata. Le prove usano la chat Android e conversazioni sintetiche isolate. La versione già installata avvia temporaneamente il codice da verificare. Rispetto al pacchetto misurato cambiano soltanto i due file di interfaccia per il collaudo, `chat_view.py` e `continuita_qa.py`. I controlli di ripristino includono il file di avvio, il modello e la voce.

I tempi vanno dall’invio al primo testo visibile e al completamento. Le mediane appaiate includono solo i messaggi completati nelle due prove. Le mancate consegne sono riportate separatamente. La temperatura della batteria, la lunghezza della risposta e la variabilità della generazione possono modificare i tempi. La valutazione manuale conosceva la versione. Conta come corretta una risposta che conserva i fatti richiesti, le persone e l’eventuale incertezza. Una risposta che inventa un fatto è errata anche se contiene un dettaglio corretto. I messaggi narrativi privi di domanda sono esclusi dal punteggio sulle domande.

## Risultati delle revisioni di sviluppo

| Serie | Complete | Bloccate | Tronche |
| --- | ---: | ---: | ---: |
| 168 turni | 160 | 2 | 6 |
| 180 turni, inclusi i 168 precedenti | 177 | 3 | 0 |

Nella seconda serie i tre blocchi hanno riguardato un’affermazione personale senza riscontro, una ripetizione e uno scambio di soggetto. Sui 157 turni comuni consegnati da entrambe le revisioni, la mediana al primo testo è salita da 3,97 a 4,13 secondi. Il tempo mediano di generazione registrato dal motore è salito da 3,58 a 3,77 secondi. Non è possibile isolare la causa da queste sole osservazioni.

Nella serie da 180 turni sono risultate corrette 54 domande su 67. Altre 2 hanno avuto una risposta parziale e 11 una risposta errata. Sui 40 turni comuni alla prima prova .124, 39 coppie si sono concluse. La mediana al primo testo è scesa da 3,83 a 3,79 secondi. Le risposte corrette sulle 16 domande sono passate da 13 a 15. Il codice successivo corregge una precedenza tra la ricerca di un nome senza conferma e la lettura delle intenzioni. Per questo motivo i risultati dei 180 turni appartengono alla revisione precedente all’APK finale.

## Confronto a telefono caldo sul codice dell’APK

La .124 e la .125 sono state provate in sequenza su 40 messaggi identici. Temperatura mediana della batteria 37,0 e 37,7 °C nelle coppie completate. Una risposta si è interrotta nella .124. Nella .125 sono state bloccate due reazioni allo stesso racconto sul mosaico, una per attribuzione personale senza riscontro e una per commento interno. Le misure di velocità escludono tutti e tre i casi.

| Indicatore | .124 | .125 |
| --- | ---: | ---: |
| Messaggi completi | 39/40 | 38/40 |
| Domande corrette alla revisione manuale | 13/16 | 15/16 |
| Primo testo, mediana su 37 coppie | 4,09 s | 3,65 s |
| Risposta completa, mediana su 37 coppie | 4,39 s | 3,70 s |
| Token di ragionamento, mediana | 64 | 64 |
| Token della risposta, mediana | 17 | 13 |

Il primo testo è arrivato prima in 27 coppie su 37. Le mediane sono scese del 10,9% per il primo testo e del 15,7% per il completamento. Nelle 34 coppie con differenza di temperatura entro 1 °C, stesso stato termico e stessa disponibilità di ragionamento, il primo testo è passato da 4,01 a 3,59 s. Rispetto alla prima prova .124, iniziata a telefono più freddo, il vantaggio si riduce al 2,4% su 38 coppie. La diversa lunghezza delle risposte influisce sui tempi. Questi dati non dimostrano un’accelerazione costante del motore.

Nella domanda sulla posizione della bussola la .125 riconosce che il dato è ignoto ma mostra anche un’etichetta interna. La risposta è conteggiata come parziale. Le 16 domande misurano il recupero dei fatti e non rappresentano l’intera esperienza di conversazione.

## Verifica conclusiva

L’ultima revisione è stata provata su 64 turni. Comprende i 40 del confronto a caldo, 12 riprove e 12 turni su storie scritte dopo aver fissato il codice dell’APK. Sono arrivate 62 risposte complete, con i due blocchi indicati sopra e nessuna interruzione per lunghezza. Sulle 28 domande il giudizio è stato di 25 corrette, una parziale e due errate. Sui 24 turni oltre il confronto, le domande corrette sono state 10 su 12.

Le tre storie nuove sull’attribuzione di un risultato hanno superato le sei domande prima e dopo la conferma. In una reazione intermedia, però, il modello ha scambiato la restauratrice con il burattino. In altre risposte ha attribuito all’assistente il mosaico dell’utente, ha inventato un invito e ha confuso un esito sconosciuto con la certezza che nessuno avesse ricevuto l’oggetto. In 12 turni su 64 il testo ha ripetuto integralmente il messaggio, ignorando punteggiatura e maiuscole. Il rilevatore non ha segnalato sequenze anomale di zeri o simboli.

Un’ulteriore criticità riguarda i racconti ambigui. Nella serie da 180 turni una frase su una luce lasciata accesa ha ricevuto una risposta allarmante, priva di riscontro. Quel dialogo non è tra i 64 riprovati. La qualità delle reazioni spontanee rimane un limite alla pubblicazione.

## Controlli riproducibili

- La suite offline della versione finale ha raccolto 5.699 test, 5.684 superati e 15 saltati. Sono passati i controlli dell’interfaccia JavaScript, del pacchetto Android e dei collegamenti dei moduli principali.
- Un collaudo locale separato ha eseguito 9.000 verifiche sintetiche sullo stato del dialogo, incluse 600 con 160 messaggi interposti. Queste prove esercitano la selezione delle informazioni e non valutano la qualità del testo generato.
- Le misure sul Galaxy includono 754 turni su diverse revisioni, con ripetizioni. I sei turni di un gruppo ripartito da zero non sono conteggiati. Una serie intermedia fermata al turno 50 è inclusa solo per i 50 risultati registrati.
- L’APK di sviluppo riutilizza le librerie native della .124. Sono stati controllati firma di debug, allineamento, corrispondenza del pacchetto e dei file di avvio, verifica di 442 file, avvio concorrente e riparazione. L’APK finale non è stato installato sopra l’app abituale.

Per generare nuove serie, eseguire `python3 tools/heldout_dialogues.py --help` e scegliere una cartella nuova. Conservare separatamente le risposte attese. Per i test offline del sorgente usare `python3 tools/run_tests.py --batch-size 48 --timeout 240 --output test-results` in un ambiente con i requisiti di test. La prova finale locale ha usato gruppi da 156.

SHA-256 del codice impacchettato `094fe6b06bff6ce9e8c0a66aaea418fa88d4b0756295e80dd58d98140c010174`.

SHA-256 dell’APK locale `974348b3a4b6e8b4f3c55837df16828011f425862979334f832f2e25dbe0331d`.
