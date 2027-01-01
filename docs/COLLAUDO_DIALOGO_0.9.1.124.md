# ALLMA 0.9.1.124 su Android

Build ARM64 102722. Il Core collega le dichiarazioni della stessa conversazione e distingue chi ha parlato, chi ha compiuto un’azione e chi ne ha ricevuto l’effetto. Le correzioni aggiornano il fatto interessato. Per le domande mirate, quando la finestra recente è piena, il Core può consultare fino a 384 messaggi dell’utente nella stessa conversazione, rispettando i filtri di memoria. Il modello continua a generare la risposta.

## Prova sul Galaxy S25 Ultra

Abbiamo ripetuto gli stessi 119 turni sintetici in italiano e inglese con Qwen 3.5 2B Q4_K_M su OpenCL, temperatura di generazione 0,6. Il confronto riguarda due revisioni di sviluppo successive alla .123. La prima includeva già parte delle modifiche al dialogo. Sarebbe improprio attribuire queste differenze al passaggio diretto dalla .123 alla .124.

La valutazione manuale, senza mascherare la versione, considera corretta una risposta che conserva i fatti richiesti e i ruoli delle persone. I risultati riguardano questi dialoghi e includono gli effetti dei turni precedenti.

| Turni valutati | Prima | .124 |
| --- | ---: | ---: |
| Domande riformulate | 11/24 | 24/24 |
| Domande aggiuntive | 10/51 | 45/51 |
| Risposte coerenti ai racconti | 17/44 | 42/44 |
| Totale coerente | 38/119 | 111/119 |
| Risposte consegnate | 114/119 | 119/119 |

Nella prova finale 6 risposte erano parziali e 2 errate. Nessuna risposta si è interrotta e il controllo non ha rilevato sequenze anomale di zeri o simboli. In 49 delle 69 domande riuscite il Core ha ricavato la formulazione finale dai fatti riferiti dall’utente. Il punteggio misura quindi il sistema completo. I test locali simulano anche il recupero di un dato univoco dopo una generazione troncata. Il telefono non ha attivato questo recupero nei 119 turni finali.

## Tempi e limiti

Sulle 114 coppie con consegna in entrambe le versioni, la mediana al primo testo visibile è passata da 5,07 a 3,73 secondi. Quella alla risposta completa è passata da 5,52 a 3,82 secondi. Il budget e il consumo mediano del ragionamento sono rimasti a 64 token.

Le risposte generate sono diventate più brevi, con una mediana da 38,5 a 9,5 token. Anche la temperatura mediana della batteria è cambiata, da 34,9 a 37,6 °C. In una riprova separata, con 9 coppie a temperature simili, il primo testo è arrivato in 4,84 e 3,59 secondi rispettivamente. Il campione è piccolo. Questi tempi non permettono di stimare il guadagno su risposte lunghe o su altri modelli.

La naturalezza resta il limite principale. In 34 racconti su 44 ALLMA ha ripetuto il messaggio quasi alla lettera. Restano difficili le domande su informazioni assenti, i riferimenti ambigui e le situazioni ipotetiche.

## Verifica del pacchetto

Il collaudo ha usato una sessione isolata con strumenti di misura nell’interfaccia. L’APK di sviluppo usa i componenti nativi e la firma di debug della .123. Il pacchetto di esecuzione prima dell’aggiunta degli strumenti di misura coincide con quello distribuito, con SHA-256 `a56e88224c7c1e5af687e5b30f3120f7f8ede979e2424a6edfb0164ab63fcdbf`. La verifica locale ha controllato la firma, i 442 file, cinque avvii concorrenti del caricatore e il ripristino dopo un danneggiamento simulato in una copia temporanea.

Per ripetere i controlli locali sul dialogo dalla radice del progetto con le dipendenze di test installate, eseguire

```bash
python -m pytest -q -o addopts= tests/regression/test_dialogue_{account,alignment,links,meaning,state}.py
```

Per compilare e verificare l’APK consultare la [guida Android](../README_ANDROID.md).
