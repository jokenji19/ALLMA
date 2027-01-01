# ALLMA su Android

Per la versione del codice consulta [README](README.md). Le versioni distribuite si trovano su [GitHub Releases](https://github.com/jokenji19/ALLMA/releases). La build di sviluppo è firmata con una chiave di debug. Per aggiornare un telefono senza perdere i suoi dati serve la stessa firma dell’app installata.

## Uso sul telefono

Installa il modello dal gestore di ALLMA. Per il confronto di riferimento usiamo Qwen 3.5 2B Q4_K_M con OpenCL. Una volta installate le risorse puoi tenere la chat locale senza un computer o un server. Ricerca sul web e download richiedono rete. La voce, la trascrizione e la visione dipendono dalle risorse scaricate e dai permessi. MiniCPM5 richiede un collaudo distinto.

## Compilazione

Il riferimento riproducibile per ambiente Linux e dipendenze è [build-apk.yml](.github/workflows/build-apk.yml). La configurazione Android è in [buildozer.spec](buildozer.spec). Usa Python 3.11, Buildozer, JDK e Android SDK con gli strumenti della configurazione. Il target è arm64-v8a. Dalla radice del progetto esegui

```bash
python3 tools/build_android_safe.py
```

Per verificare le sorgenti senza una compilazione nativa esegui

```bash
python3 pack_brain.py
python3 tools/audit_dialogue_bundle.py > /tmp/allma-runtime.json
python3 tools/audit_module_connections.py --check /tmp/allma-imports.json
python3 -m pytest -o addopts="" -q tests/regression
```

Il file [runtime-files.txt](runtime-files.txt) elenca i componenti distribuiti. Aggiornalo in ordine alfabetico quando aggiungi o sposti moduli. Il comando produce in `.allma-build/` un archivio, l’indice delle impronte e i tre file di avvio. Il processo di compilazione prepara anche il manifesto nativo, poi controlla l’APK con `tools/verify_android_apk.py`. Il controllo richiede `aapt`. Il numero di versione deve concordare tra README, specifica e manifesto Android. Il file `main.py` rimane leggibile e invariato.

Android carica l’interfaccia iniziale dalle risorse dell’APK. Il programma e il servizio condividono una cartella privata di solo codice esclusa dal backup. Al riavvio controllano i file rispetto all’indice presente nell’APK. Se mancano file o ne cambia il contenuto, preparano e verificano una copia completa prima di utilizzarla.

## Dati e ripristino

La cronologia attiva usa SQLite e file locali nello spazio privato dell’app. Non è cifrata separatamente da ALLMA. Le nuove copie automatiche Android sono cifrate e legate a una chiave locale di Android Keystore. Le copie precedenti restano leggibili nel formato ZIP e seguono la normale rotazione. I file temporanei usati per la verifica sono privati e possono contenere dati in chiaro durante l’operazione.

Prima di disinstallare, azzerare i dati o cambiare dispositivo, esporta una copia con password e conservala separatamente. La copia locale dipende dalla chiave del dispositivo. In caso di errore di cifratura ALLMA mantiene le copie precedenti e rinuncia a pubblicare quella nuova. I pesi dei modelli e gli indici ricostruibili non fanno parte del backup.

## Collaudo

La suite di regressione è un controllo parziale. Per ripetere anche gli altri test offline di GitHub, usa Python 3.11 con le dipendenze di `requirements-ci.txt` e la stessa configurazione del [workflow Android](.github/workflows/build-apk.yml). Su Linux senza schermo anteponi `xvfb-run -a` al comando.

```bash
python3.11 tools/run_tests.py --batch-size 48 --timeout 240 --output test-results
```

Controlla il riepilogo in `test-results/summary.json`. GitHub esegue separatamente la prova del modello emotivo.

Per il confronto registra modello, acceleratore, temperatura di campionamento, stato termico e budget di ragionamento. Confronta gli stessi dialoghi in cronologie isolate, misura il tempo dall’invio al primo testo visibile e quello al completamento. Esamina separatamente correttezza, risposte interrotte, ripetizioni e scambi di persona. Genera le prove inedite dopo aver fissato le sorgenti. Conserva le attese fuori dall’app.
