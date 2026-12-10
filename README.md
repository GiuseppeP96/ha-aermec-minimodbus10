# Aermec MINIMODBUS10 — integrazione Home Assistant

**Prototipo sperimentale: non collaudato su Home Assistant né su gateway o impianti reali.** Non utilizzare per il controllo di impianti in esercizio prima di aver verificato indirizzi, valori e modalità con il produttore e su un impianto di prova. Le scritture sono disabilitate per impostazione predefinita.

Integrazione custom indipendente, ispirata all'organizzazione di [daikin_d3net](https://github.com/martinstafford/daikin_d3net), basata sul manuale Aermec MINIMODBUS10 protocollo 2.2, documento 5389978_02.

## Funzionalità previste

- Trasporti configurabili: RTU seriale RS485 (default 9600 8N1), Modbus TCP e RTU su TCP tramite convertitore compatibile.
- Scansione delle unità interne ed esterne all'avvio; ricaricare l'integrazione dopo modifiche alla topologia.
- Un dispositivo e un'entità climate per unità interna individuata. Il dispositivo interno viene collegato alla rispettiva unità esterna quando il registro di associazione è disponibile.
- Diagnostica di unità esterne: temperatura ambiente, conteggio unità interne in funzione, modo operativo, stato compressore, sbrinamento e alcuni allarmi. Diagnostica delle unità interne e temperatura di mandata.
- Comandi individuali di modo, accensione/spegnimento e temperatura **solo se abilitati esplicitamente**. Non sono esposti comandi di emergenza, gruppo o blocco remoto. Le modalità disponibili dipendono dal modello e dalle condizioni dell'impianto; il gateway può rifiutare o non applicare un comando.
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

La scansione iniziale crea le entità corrispondenti alle coil di presenza rilevate; gli errori iniziali del gateway possono richiedere un successivo tentativo. La scansione non aggiorna automaticamente l'elenco delle unità durante il funzionamento.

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

## Test offline

Dalla radice del progetto:

```sh
python3 -m unittest discover -s tests -v
```

I test usano un client simulato e non verificano Home Assistant, la versione effettiva di pymodbus, il convertitore o il comportamento dell'impianto. La prima prova reale deve essere **in sola lettura**, confrontando i valori con il pannello locale e il manuale. Verificare riconnessioni, diagnostica, associazione delle unità e codifica delle temperature prima di considerare qualsiasi prova di scrittura.

## Stato del progetto

Il repository GitHub è indicato nel manifest. Nessuna compatibilità con modelli specifici o versioni di Home Assistant è stata certificata.
