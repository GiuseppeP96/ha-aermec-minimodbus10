# Aermec MINIMODBUS10 — integrazione Home Assistant

**Prototipo sperimentale: non collaudato su Home Assistant né su gateway o impianti reali.** Non utilizzare per il controllo di impianti in esercizio prima di aver verificato indirizzi, valori e modalità con il produttore e su un impianto di prova. Le scritture sono disabilitate per impostazione predefinita.

Integrazione custom indipendente, ispirata all'organizzazione di [daikin_d3net](https://github.com/martinstafford/daikin_d3net), basata sul manuale Aermec MINIMODBUS10 protocollo 2.2, documento 5389978_02.

## Funzionalità previste

- Trasporti configurabili: RTU seriale RS485 (default 9600 8N1), Modbus TCP e RTU su TCP tramite convertitore compatibile.
- Scansione delle unità interne ed esterne all'avvio e poi ogni 10 cicli di aggiornamento; il pulsante «Restart scan» forza una nuova scansione (vedi sezione dedicata).
- Un dispositivo e un'entità climate per unità interna individuata. Il dispositivo interno viene collegato alla rispettiva unità esterna quando il registro di associazione è disponibile.
- Diagnostica di unità esterne: temperatura ambiente, conteggio unità interne in funzione, modo operativo, stato compressore, sbrinamento e alcuni allarmi. Diagnostica delle unità interne e temperatura di mandata.
- Comandi individuali di modo, accensione/spegnimento, temperatura e blocco sperimentale della sola accensione **solo se abilitati esplicitamente**. Non sono esposti comandi di emergenza, gruppo o blocco remoto completo. Le modalità disponibili dipendono dal modello e dalle condizioni dell'impianto; il gateway può rifiutare o non applicare un comando.
- La velocità effettiva della ventola è esposta come diagnostica. Il comando della ventola è disponibile solo con scritture abilitate; la velocità effettiva non coincide necessariamente con l'impostazione richiesta. Le funzioni avanzate non sono ancora esposte.

## Spegnimento delle unità interne

Quando le scritture sono abilitate, sono disponibili due pulsanti sperimentali,
disabilitati nel registro entità per impostazione predefinita: uno per le unità
interne associate a un sistema esterno e uno per tutte le unità interne rilevate
dal gateway. Entrambi inviano singoli comandi OFF tramite FC16 al registro 102
di ciascuna unità, non il comando di gruppo né l'arresto di emergenza.

La selezione per sistema si interrompe prima di scrivere se un'associazione non
è valida. Una scansione può non rilevare unità assenti o non comunicanti: il
comando generale non garantisce che tutte le unità fisiche siano spente. Vengono
segnalati errori e mancate conferme immediate, ma la rilettura del registro non
certifica l'arresto fisico del compressore; il risultato può essere parziale.

Il manuale MVAM (§1) avverte di non spegnere l'unità prima di cinque minuti
dall'avvio. L'integrazione non conosce il tempo di funzionamento e **non applica
automaticamente questo vincolo**. Non usare questi pulsanti su impianti in
esercizio prima del collaudo e della verifica con personale qualificato.

## Blocco dell'accensione locale (sperimentale)

Con le scritture abilitate è disponibile, per ogni unità interna rilevata,
uno switch **Blocco accensione locale (sperimentale)**, disabilitato nel
registro entità per impostazione predefinita. Lo switch usa la coil
`305 + 64 × (n − 1)` (shielding ON): ON richiede il blocco dell'accensione,
OFF ne richiede la rimozione. Non invia comandi di accensione o spegnimento.
Il bit 292 è invece un blocco remoto distinto e non è implementato. Non è
implementato nemmeno il comando di blocco globale, solo scrivibile.

La scrittura usa FC15 e viene seguita dalla lettura della coil. Una lettura
corrispondente indica il valore riferito dal gateway, non dimostra che
l'unità o il suo comando locale abbiano applicato il blocco. Un errore o un
timeout dopo la scrittura lascia l'esito incerto: controllare lo stato prima
di intervenire. Se la lettura della coil fallisce, lo switch diventa
indisponibile quando il coordinatore aggiorna i dati.

Per una futura programmazione fuori orario, la sequenza da collaudare è:
1. Spegnere le unità interessate e verificarne lo stato.
2. Richiedere il blocco dell'accensione per le singole unità e verificare
   il risultato, segnalando eventuali errori o unità non disponibili.
3. All'inizio dell'orario consentito, rimuovere il blocco senza inviare ON.

Non è installata alcuna automazione oraria. Le unità non rilevate o non
raggiungibili possono non ricevere i comandi. Una conferma immediata di OFF
non garantisce l'arresto fisico. Il manuale MVAM avverte di non spegnere
l'unità prima di cinque minuti dall'avvio: l'integrazione non applica questo
vincolo. Il manuale del gateway segnala che lo shield ON interferisce con il
timer locale; permanenza dopo riavvii, effetti su telecomandi e priorità di
altri controlli vanno verificati con Aermec e con personale qualificato su
una sola unità prima di qualsiasi automazione. Prevedere segnalazioni e una
procedura manuale di sblocco; non usare l'arresto di emergenza per gli orari.

## Limite di potenza

Sono disponibili entità numeriche sperimentali, disabilitate per impostazione
predefinita e create solo se le scritture sono abilitate:

- Per ogni sistema esterno: limite capacità (word 3302 + 10 × (sistema − 1),
  30–100%, e limite potenza richiesta (word 3305 + 10 × (sistema − 1)),
  0 oppure 30–100%. Entrambi sono leggibili e scrivibili.
- Sul gateway: comando limite potenza richiesta globale (word 3466),
  0 oppure 30–100%. È **solo scrivibile**: l'entità mostra l'ultimo comando
  confermato dal gateway durante la sessione corrente, non un valore riletto.
  Il comando può interessare più sistemi e non conferma l'effetto fisico.

I valori sono interi; 1–29 non sono ammessi per i limiti di richiesta.
Il significato del valore 0 non è precisato nel manuale: non va assunto come
disabilitazione. I limiti di sistema vengono letti durante l'aggiornamento
del coordinatore quando le scritture sono abilitate. Un registro rifiutato o
non valido rende indisponibile la relativa entità.

Il protocollo (§5.2, punti 33–34) precisa che l'efficacia dipende dal
modello e dalla rete; il manuale MVAM (§9) descrive l'inverter ma non conferma
questi controlli per MVAM5041T. Una risposta o rilettura del gateway non
dimostra che la macchina applichi il limite, né che si tratti di un limite
garantito sui kW elettrici. Verificare con Aermec e personale qualificato,
iniziando in sola lettura e usando una misura elettrica indipendente.

## Protocollo e precauzioni

La scansione legge le coil di presenza 88–103 e 120–247 con FC01. Le letture usano FC03; le scritture di singoli registri usano FC16. Indirizzi zero-based. Modalità e velocità della ventola hanno codifiche **diverse in lettura e scrittura**. Il componente non invia broadcast.

Le temperature ambiente ai word 116 e 3307 sono descritte dal manuale come valori in decimi e «floating-point type», ma l'esatta rappresentazione del segno in un singolo registro non è chiarita. Il prototipo interpreta il registro come intero con segno a 16 bit: **questa è un'ipotesi da verificare su hardware**, in particolare per valori negativi e codici speciali.

I dati letti potrebbero non indicare se un comando è stato effettivamente applicato. Il passaggio a una modalità attiva invia due scritture distinte (modo e accensione): una può riuscire e l'altra fallire. Non utilizzare questa funzione su macchine in produzione finché non è stata collaudata.

Il protocollo prevede una sola stazione master su RS485: evitare accessi concorrenti da BMS, Node-RED o altri client, e verificare l'architettura del convertitore TCP/seriale. Non esporre Modbus direttamente su Internet.

## Installazione manuale per test

Copiare `custom_components/aermec_minimodbus10` nella cartella `config/custom_components` di un'istanza Home Assistant di test e riavviare. Aggiungere «Aermec MINIMODBUS10» da Dispositivi e servizi. Selezionare trasporto, indirizzo del gateway, porta seriale o host/porta TCP; lasciare disabilitate le scritture.

Il gateway MiniModbus10 è nativamente RTU RS485: la scelta TCP o RTU su TCP dipende dal convertitore impiegato. La compatibilità della dipendenza `pymodbus` e della porta seriale con l'installazione Home Assistant non è ancora stata verificata.

La scansione iniziale crea le entità corrispondenti alle coil di presenza rilevate; gli errori iniziali del gateway possono richiedere un successivo tentativo. Le scansioni successive (periodiche o forzate) ricaricano l'integrazione se rilevano unità nuove; le unità scomparse non vengono rimosse.

Per modificare una configurazione esistente, aprire Impostazioni → Dispositivi
e servizi → Aermec MINIMODBUS10 e selezionare «Riconfigura» dal menu della
voce. Il flusso mantiene la stessa voce e consente di modificare indirizzo
Modbus, trasporto, parametri di connessione, intervallo e abilitazione delle
scritture. La disponibilità del menu durante un errore di avvio dipende dalla
versione di Home Assistant e non è ancora stata verificata.

Il messaggio «No response received after 0 retries» significa che una singola
richiesta Modbus non ha ricevuto risposta e non è stata ritentata dal client.
Home Assistant può invece riprovare successivamente l'avvio dell'integrazione.
Il messaggio è compatibile con un gateway scollegato, ma non lo dimostra:
se persiste a gateway collegato verificare indirizzo, trasporto e cablaggio.
I retry del client sono disabilitati anche per evitare la ripetizione automatica
di scritture dall'esito incerto.

La scansione ha un timeout complessivo di 30 secondi e ogni aggiornamento di
120 secondi. Dopo un errore di trasporto o una richiesta annullata, il client
viene ricreato al tentativo successivo; le scritture fallite non vengono
ripetute automaticamente. Risposte Modbus negative o dati incompleti di una
singola unità rendono indisponibile quella unità senza bloccare le altre;
un errore di trasporto può invece rendere indisponibile l'intero aggiornamento.
La riconnessione deve ancora essere verificata sul gateway reale.

## Sospensione delle letture e riscansione

Se 5 cicli di aggiornamento consecutivi falliscono interamente, l'integrazione **sospende il polling** per non insistere su una linea guasta.

**Conta come ciclo fallito:** errore di trasporto (connessione rifiutata, timeout, nessuna risposta), scansione fallita o incompleta, oppure **nessuna unità rilevata risponde correttamente**.
**Non conta:** un'exception response Modbus, una risposta incompleta o un dato non valido su una singola unità, finché almeno un'altra unità risponde. Un timeout, invece, fa fallire l'intero ciclo anche se riguarda una sola unità: un'unità spenta che causa timeout può quindi portare alla sospensione. Il comportamento reale del gateway con unità assenti va verificato sul campo.

- Il sensore diagnostico **Polling suspended** (sul dispositivo gateway) diventa attivo e riporta il numero di fallimenti consecutivi.
- Il pulsante **Restart scan** azzera il contatore, rilegge le coil di presenza e riprende il polling. È sempre disponibile, anche con le scritture disabilitate e durante la sospensione.
- **Recupero automatico:** durante la sospensione viene eseguita una sola lettura di prova (una coil) dopo 5, 15, 30 minuti e poi **ogni ora, senza fermarsi**. Se il gateway risponde (anche con un'exception response Modbus) il polling riprende e la presenza delle unità viene riletta. Il contatore dei tentativi si azzera quando un aggiornamento completo riesce.
- La presenza delle unità viene riletta ogni 10 cicli. Se compaiono unità nuove l'integrazione si ricarica per crearne le entità. Le unità scomparse non vengono rimosse: diventano non disponibili.

Il limite di 5 fallimenti è fisso nel codice (`FAILURE_LIMIT` in `protocol.py`). Il comportamento è coperto solo da test offline, non verificato in Home Assistant.

## Test offline

Dalla radice del progetto:

```sh
python3 -m unittest discover -s tests -v
```

I test usano un client simulato e non verificano Home Assistant, la versione effettiva di pymodbus, il convertitore o il comportamento dell'impianto. La prima prova reale deve essere **in sola lettura**, confrontando i valori con il pannello locale e il manuale. Verificare riconnessioni, diagnostica, associazione delle unità e codifica delle temperature prima di considerare qualsiasi prova di scrittura.

## Stato del progetto

Il repository GitHub è indicato nel manifest. Nessuna compatibilità con modelli specifici o versioni di Home Assistant è stata certificata.

### Test con Home Assistant reale

I test in `tests_ha/` girano contro il core di Home Assistant (installato con `pytest-homeassistant-custom-component`, richiede Python 3.14) con un client Modbus simulato. Coprono setup, scaricamento, sospensione e riavvio del polling, sonda automatica, config flow (inclusa la verifica della connessione) e diagnostics:

```sh
pip install pytest-homeassistant-custom-component pytest-cov pymodbus==3.13.1 pyserial==3.5
python -m pytest -q tests_ha --cov=custom_components/aermec_minimodbus10
```

Copertura misurata dei soli `tests_ha`: VMF-E6 84%, MINIMODBUS10 66% (la logica dei gateway è coperta in più dagli unittest). Restano non coperti, tra l'altro, le entità con scritture abilitate e molte diramazioni d'errore. Non sostituiscono la prova su hardware reale.

## Mirror MQTT per un Home Assistant remoto (opzionale)

Da Opzioni → «Mirror MQTT» l'integrazione può pubblicare le proprie entità su un broker MQTT con TLS e accettare i comandi dal broker. Serve a replicare le entità su un Home Assistant remoto (per esempio in cloud) senza VPN.

- Usa un **client MQTT proprio**, non l'integrazione MQTT di Home Assistant. In locale non occorre configurare MQTT e non si creano entità MQTT duplicate.
- L'Home Assistant remoto deve avere l'integrazione MQTT collegata allo stesso broker, con lo stesso prefisso di discovery (predefinito `homeassistant`). Le entità compaiono da sole.
- Accesso con certificato client (file CA, certificato e chiave sul filesystem dell'host locale); utente e password sono facoltativi. Il form verifica che i file esistano e che il broker risponda.
- L'opzione «Verifica il certificato del broker» è attiva di default. Va disattivata solo se il certificato del broker non è firmato dalla CA o non è emesso per il suo nome host (equivale a `reject_unauthorized: false` di Zigbee2MQTT): la connessione resta cifrata, ma un server che si spaccia per il broker non verrebbe riconosciuto. In caso di errore la causa esatta è scritta nel log.
- Sono replicate le entità abilitate di tipo sensor, binary_sensor, climate, switch, number, select e button. Le entità disabilitate di default vanno prima abilitate in locale.
- **Entità di diagnostica:** non vengono replicate, a meno di attivare «Replica le entità di diagnostica» nelle opzioni MQTT della voce. Disattivando l'opzione, quelle già pubblicate vengono rimosse dal broker alla connessione successiva. Cambiare credenziali, certificati o questa opzione non ricrea le altre entità nel cloud: solo un cambio di broker o di prefisso le sposta.
  Per gli Aermec conviene attivarla: allarmi e guasti sono entità di diagnostica.
- I comandi ricevuti eseguono il servizio Home Assistant sull'entità locale, con gli stessi controlli di un comando dall'interfaccia: se le scritture sono disabilitate nella configurazione, il comando viene rifiutato. Sono accettati solo comandi per entità di questa voce.
- Disponibilità: un topic con last-will segna offline tutte le entità remote se l'integrazione o la rete cade. I comandi non sono retained, quindi un comando inviato mentre l'integrazione è offline non viene eseguito al ritorno.
- Se si sostituisce un bridge Node-RED con questo mirror, va spento il bridge per le stesse entità, altrimenti nel cloud compaiono doppie.
- Disattivando il mirror (o cambiando broker o prefisso, o eliminando la voce) i topic retained vengono cancellati dal broker e le entità spariscono dall'Home Assistant remoto. Se il broker non è raggiungibile in quel momento resta un avviso nel log e i topic restano sul broker.
- Gli identificativi coincidono con quelli del vecchio bridge Node-RED (`unique_id` `ha_bridge_<entity_id>` e `default_entity_id` uguale all'entity_id locale): nel cloud le entità mantengono lo stesso entity_id. I comandi retained vengono ignorati.
- Le modifiche fatte in locale si propagano subito al cloud, anche dopo l'attivazione del mirror: nome dell'entità, nome del dispositivo, disabilitazione o eliminazione (l'entità sparisce dal cloud). Le modifiche fatte mentre il mirror è spento vengono applicate alla riconnessione successiva. Cambiare l'entity_id locale crea invece un'entità nuova nel cloud, perché l'identificativo remoto deriva dall'entity_id (compatibilità con il vecchio bridge Node-RED): la cronologia e le personalizzazioni fatte nel cloud su quella entità vanno perse. Un nome personalizzato nel cloud ha la precedenza su quello inviato dal locale.
- I certificati e la password sono salvati nelle opzioni della voce. Copiarli in backup richiede attenzione.

## Bus condiviso e letture a blocchi

- Più voci di configurazione sulla stessa porta seriale o sullo stesso convertitore TCP condividono un solo client e si alternano richiesta per richiesta, anche con le altre integrazioni Modbus (VMF-E6, temperature collector, relè Waveshare). Se la stessa seriale è usata con baud rate diversi vale il primo caricato.
- Le unità interne ed esterne vicine vengono lette con una sola richiesta. Il manuale ammette al massimo 127 word per lettura (5 unità interne per richiesta); le coil sono limitate a 128 bit per richiesta, perché il manuale non indica un massimo. Si leggono solo unità presenti secondo le coil di presenza e mai unità intermedie assenti.
- Se il gateway rifiuta un blocco, le unità vengono rilette una a una e la dimensione massima del blocco si riduce. Un'unità che non risponde o un valore fuori range rendono non disponibili solo quell'unità o quel campo.
- Il guadagno dipende dal tempo di risposta del gateway: va misurato sul campo confrontando la durata del ciclo prima e dopo.
