# Chat libera sul Galaxy dopo la .125

Il confronto riguarda la base di sviluppo `4eee0c7` e la revisione `31bcd26`. La verifica usa il codice di dialogo in una sessione Android isolata, ospitata dall’APK di collaudo .120. Il confronto degli archivi ha rilevato differenze solo nei due file di interfaccia usati per le misure. Qwen genera localmente. Sono rimasti invariati i limiti di generazione e le impostazioni di rete.

## Cambiamenti

Il Core ricostruisce il contesto dei racconti brevi da un massimo di cinque messaggi adiacenti dell’utente. Separa la frase attuale dalle precedenti e distingue le osservazioni dai comandi e dalle domande. Usa gli interventi verificati della conversazione, senza promuovere a fatti le ipotesi dell’assistente. Questa selezione è temporanea e non scrive nuovi ricordi.

Il riconoscimento di una continuazione consente di scegliere direttamente la conversazione come risorsa quando non c’è un compito ulteriore. Le richieste esplicite, il recupero da archivio e i vincoli di formato conservano i percorsi dedicati. La revisione del testo può cambiare la persona grammaticale di un evento ripreso per intero. Non ci sono risposte associate ai messaggi di prova né dipendenze del Core da un motore specifico.

## Prove ripetibili

La [serie dei messaggi](../tests/dialogue/free_chat.json) contiene 26 dialoghi in ordine. Aprire una nuova conversazione per ogni gruppo. Inviare ogni messaggio dopo il completamento del precedente. Confrontare i primi 14 gruppi tra le revisioni senza modificare la sequenza. I successivi 8 gruppi servono per la verifica estesa. Gli ultimi 4 sono stati eseguiti solo sulla revisione finale. Questi esempi sono ora parte del progetto e vanno considerati casi di regressione nelle prove successive.

Le misure sono state raccolte su Galaxy con Qwen 3.5 2B Q4_K_M, OpenCL e temperatura di generazione 0,6. Isolamento dei dati, risposta sullo schermo e stato del modello sono stati verificati con un banco di prova locale esterno al pacchetto. Il collaudo ha confrontato l’impronta dell’APK e del file di avvio oltre alle impostazioni di voce e modello dopo il ripristino.

## Risultati

| Campione | Risposte complete | Bloccate | Interrotte |
| --- | ---: | ---: | ---: |
| .125, prima misura | 59/64 | 2 | 3 |
| Revisione, stessi messaggi | 60/64 | 3 | 1 |
| Revisione, altri dialoghi | 68/68 | 0 | 0 |
| Revisione, totale | 128/132 | 3 | 1 |

I cinque casi inizialmente falliti sono stati consegnati. Restano errori diversi ai turni 27, 30, 43 e 48. Il primo riguarda l’identità, i due successivi l’attribuzione del soggetto. L’ultimo è una risposta interrotta. Nella serie finale non sono emerse sequenze anomale di zeri o simboli. In due casi la risposta ha ripetuto le parole dell’utente.

Le durate sono mediane sui soli messaggi completati da entrambe le versioni. La misura parte dall’invio e comprende l’interfaccia. Ogni riga presenta prima la .125 e poi la revisione.

| Campione | Coppie | Primo testo | Fine risposta |
| --- | ---: | ---: | ---: |
| Confronto iniziale | 55 | 4,40 s → 4,42 s | 4,71 s → 4,63 s |
| Senza domanda finale | 43 | 4,62 s → 4,37 s | 4,71 s → 4,45 s |
| Seconda prova della .125 | 58 | 4,87 s → 4,39 s | 5,07 s → 4,53 s |
| Seconda prova, condizioni simili | 35 | 4,34 s → 4,35 s | 4,59 s → 4,45 s |

Le condizioni simili richiedono lo stesso stato termico di Android, temperatura della batteria entro un grado e identica disponibilità di token di ragionamento. Nella prima misura la batteria era tra 32,3 e 35 °C, contro 36,8–40,6 °C sugli stessi turni della revisione. Nella seconda prova della .125 la batteria era tra 37,9 e 40,1 °C, con 62/64 risposte complete. Il budget e il consumo mediani del ragionamento nella prima comparazione sono 64 token per entrambe le revisioni. L’assegnazione dinamica cambia da un messaggio all’altro.

Nelle 35 coppie a condizioni simili la revisione ha anticipato il primo testo in 18 casi. La differenza mediana calcolata per singolo messaggio è di −2,1 ms. Il tempo mediano di avvio è pressoché invariato. Il 90° percentile è sceso da 7,32 a 6,22 secondi.

## Limiti osservati

Ho classificato manualmente i messaggi senza punto interrogativo finale, assegnando una sola categoria prevalente per risposta. Fra i 51 messaggi comuni, gli scambi di persona o di ruolo osservati passano da 11 a 5. Le risposte pertinenti e specifiche passano da 5 a 9 e quelle generiche da 9 a 19. Nella seconda esecuzione della .125 sugli stessi 51 messaggi ho contato 8 scambi di persona, 8 risposte pertinenti e 9 generiche. La variazione fra le due prove della base limita la precisione delle stime. Fra i 61 ulteriori messaggi senza domanda, 17 presentano ancora un errore di attribuzione. Una risposta completa può essere semanticamente sbagliata. Si tratta di una lettura singola di conversazioni sintetiche, con campionamento variabile e senza una valutazione indipendente.

Il ponte di carta mette in evidenza una correzione che non sostituisce sempre l’attribuzione precedente. La mappa del porto mostra una confusione fra nonno e nonna. Le risposte al racconto del coro possono ancora far parlare ALLMA al posto della persona che canta. Prima di considerare stabile la comprensione, verificare questi errori su ulteriori dialoghi e distinguere una semplice ripetizione dalla capacità di seguire il nuovo dettaglio.

La suite locale sul codice finale ha superato 5.712 prove con 15 escluse. Verifiche mirate in [test_dialogue_story.py](../tests/regression/test_dialogue_story.py). Le prove del Core usano dati sintetici e non misurano la qualità delle risposte di un modello.
