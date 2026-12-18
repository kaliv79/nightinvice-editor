# ViceCut

Editor locale per un video di gameplay: logo, musica, ritaglio, titolo, formati social ed effetti. Non è CapCut e non carica nulla online.

## Come installarlo

1. Apri `ViceCut.dmg` (sulla Scrivania, oppure in `Scrivania/twitch`).
2. Trascina **ViceCut** nella cartella **Applicazioni**.
3. Apri ViceCut da Applicazioni. Si apre una finestra di ViceCut, senza il browser.
4. Se macOS blocca l'app: tasto destro su ViceCut, poi **Apri**, poi **Apri**.

Per chiudere, chiudi la finestra: ViceCut esce e il server locale si ferma.

I sorgenti restano in `/Users/quaregna/Projects/nightinvice-editor`. Da lì si può ancora fare doppio clic su `start.command`.

L'app già costruita è `dist/ViceCut.app`. Il disco è `dist/ViceCut.dmg` (la build lo copia anche sulla Scrivania, se può). Dentro l'app ci sono l'editor, il server e il riconoscimento vocale per i sottotitoli. Per rifarla: `./build-mac.sh`. Su questo Mac il binario è Apple silicon (arm64): gli strumenti da riga di comando non collegano anche la versione Intel.

## Applicazione per iPhone

1. Apri `ios/ViceCut.xcodeproj` con Xcode.
2. Nel target ViceCut, in Signing & Capabilities, scegli il tuo team.
3. In alto scegli un iPhone oppure un simulatore e premi Run.

Su iPhone si monta e si guarda l'anteprima, con gli stessi comandi della timeline. L'export MP4, lo stabilizzatore, i sottotitoli automatici, i segni sul beat, l'XML per Premiere o DaVinci e i link dei video si fanno con ViceCut sul Mac: l'iPhone non ha ffmpeg. L'interfaccia lo dice prima di quelle azioni.

Su questo Mac, per compilare l'iPhone serve Xcode installato (non bastano gli strumenti da riga di comando). Senza un team di firma il simulatore può comunque partire da Xcode; un iPhone vero chiede il team.

## Cosa puoi fare

- Montare su una timeline: video, audio del gioco collegato, musica, testi a durata, forme, titolo e logo. Il banco riprende il montaggio a tracce di OpenCut (testo, sottotitoli, sfocatura, formati, qualità) e le scorciatoie di Wabcut (selezione, lametta, calamita, attacco e stacco, shuttle, segni, mappa tasti).
- Importare un video dal Mac, oppure incollare un link http o https e premere **Importa**. Vanno bene i siti che yt-dlp conosce (YouTube, Twitch, Vimeo e gli altri) e i file diretti mp4, mov, webm o m4v. Serve `yt-dlp` (`brew install yt-dlp`): il file resta in `imports/`. Non viene pubblicato da nessuna parte.
- Tagliare con la lametta (`C` o clic, oppure `⌘K` sul cursore), accorciare i bordi, riordinare i tagli, duplicare, annullare (`⌘Z`). `Canc` toglie il taglio e chiude il buco. `Q` e `W` accorciano il taglio sotto il cursore. `I` e `O` fissano attacco e stacco: l'export usa solo quel tratto. `T` aggiunge un testo di 5 secondi, `M` un segno. «Segni sul beat» mette i beat della musica (o del video, se non c'è musica) come segni: la calamita ci si attacca. Serve `librosa` (`python3 -m pip install librosa`); senza, ViceCut lo dice e il resto funziona. `?` apre la mappa dei tasti.
- Aggiungere testi con colore, grandezza e posizione, e forme (rettangolo, ellisse) con inizio e fine sulla timeline. Trascinarli sull'anteprima. Una frase senza durata, se non ci sono testi, resta per tutto il video.
- Mettere una dissolvenza fra un taglio e il successivo. In anteprima il video si abbassa un attimo sul taglio; nel file ffmpeg fa una vera dissolvenza incrociata, anche sull'audio collegato.
- Cercare i cambi scena del video principale: ffmpeg segna i salti di inquadratura e ViceCut li taglia.
- Importare un SRT (i tempi sono quelli del contatore) e correggere la battuta selezionata. I sottotitoli automatici restano in italiano, sul Mac.
- Trascinare il logo e il titolo sull'anteprima. Se c'è, viene proposto `Logo angolo NightInVice.png` sulla Scrivania. La musica proposta, se c'è, è `Flour on the Handle.mp3`. I volumi di gioco e musica restano il mix relativo. «Volume YouTube (−14 LUFS)», acceso di base, porta il file esportato vicino a −14 LUFS con picco vero intorno a −1,5 dBTP. «Abbassa la musica sul gioco», acceso di base, abbassa la musica quando c'è anche l'audio del gioco. Se la normalizzazione non riesce, l'export finisce comunque e lo dice. I meter a destra dell'anteprima si muovono durante il play. Si può togliere l'audio dall'export e, se la velocità non è 1×, decidere se tenere l'intonazione.
- Guardare l'anteprima in YouTube, Verticale, Quadrato o 4:3, e zoomare con + e −. Ritaglio riempie il riquadro; Sfocato lascia il video intero su uno sfondo mosso; Colore lo lascia su un colore pieno. Il formato dell'anteprima non cambia l'export, salvo che si scelga «Solo questa inquadratura».
- Esportare con ffmpeg. Di base la sequenza esce in tre file: orizzontale 1920×1080, verticale 1080×1920 e quadrato 1080×1080. «Solo questa inquadratura» scrive il formato in anteprima, oppure la larghezza e l'altezza indicate (0 e 0 = il formato). Qualità bassa, media, alta o massima. Contenitore MP4 oppure WebM, se ffmpeg ha VP9. Con «Clip da 30 secondi» o «Clip da 60 secondi» la sequenza montata viene spezzata, senza un tetto sul numero di clip. I nomi sono `Nome-clip-01-youtube.mp4` e lo stesso per verticale e quadrato. La musica riparte dall'inizio su ogni clip. Il logo c'è solo se lo scegli. I segni escono in un file di testo accanto al video.
- Velocità, specchio, dissolvenze, colore (Nessuno, Bianco e nero, Caldo, Freddo) ed effetti, tutti spenti all'inizio: Vignetta, Nitidezza, Grana, Cinema, Glitch lieve, Lampo iniziale, Stabilizza, Sfocatura.
- Sottotitoli automatici dall'audio del montaggio, visibili in anteprima e incisi nell'MP4. Esce anche un file `.srt`.
- Multicam: aggiungi altri angoli e taglia con i tasti 1–9.
- Esporta un XML per Premiere Pro e DaVinci Resolve, e riapri un XML dello stesso tipo.

Gli MP4 finiscono in `exports/`. «Apri la cartella» mostra quella cartella nel Finder.

## Cosa non fa

- Non pubblica su YouTube, Twitch o altrove.
- L'anteprima YouTube, verticale, quadrato o 4:3 è il monitor. L'export scrive i tre formati social, oppure solo la tela se lo chiedi.
- I sottotitoli usano il riconoscimento vocale del Mac, in italiano e sul dispositivo. Se il Mac lo chiede, va autorizzato in Impostazioni di Sistema, Privacy e sicurezza, Riconoscimento vocale. Si può anche importare un SRT già pronto.
- Lo stabilizzatore è quello di ffmpeg (`deshake`), non Warp Stabilizer né un flusso ottico. La sfocatura è `gblur`. Le maschere a stella, cuore e piuma, il grafico dei fotogrammi chiave e le bandiere di OpenCut non ci sono.
- Il multicam allinea gli angoli dall'inizio del file. I tasti 1–9 tagliano sul cursore. Non c'è una griglia di angoli sincronizzata sull'audio.
- L'XML è FCP7: Premiere Pro e DaVinci Resolve lo importano. La velocità della sequenza resta nel nome, i tagli sono quelli della timeline. Non ci sono AAF, OMF, EDL né FCPXML.
- WebM esce solo se questo ffmpeg ha il codificatore VP9. Altrimenti resta l'MP4.
- I cambi scena sono un passaggio `select=gt(scene)` di ffmpeg, non il rilevamento di Wabcut con i modelli. Non ci sono OpenFX, conti, cloud, né plugin Qt.

## Titolo e ffmpeg

Il titolo usa il filtro `drawtext` quando ffmpeg lo include. La build Homebrew su questo Mac non ha `drawtext` (manca libfreetype): il testo viene disegnato in Arial, bianco con ombra scura, e sovrapposto da ffmpeg. Il risultato nel MP4 è lo stesso: il titolo è inciso nel video.
