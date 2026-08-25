<script lang="ts">
    /* Clavier.
     *
     * Le champ de saisie est branché sur le clavier natif du téléphone : on tape
     * normalement, avec l'autocorrection et la dictée, et le texte part sur le PC.
     * Les touches spéciales et les raccourcis restent accessibles en dessous.
     */
    import Icon from '../components/Icon.svelte';
    import { api, reportError } from '../lib/api';
    import { notify } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';
    import { keyDown, keyUp, inputReady } from '../lib/input';

    let text = $state('');
    let sending = $state(false);
    let liveMode = $state(localStorage.getItem('kbdLive') === 'on');

    async function press(key: string) {
        tap();
        try { await api.post('/api/keyboard/press', { key }); }
        catch (e) { reportError(e); }
    }

    async function hotkey(combo: string) {
        tap();
        try { await api.post('/api/keyboard/hotkey', { combo }); }
        catch (e) { reportError(e); }
    }

    async function sendText(keepFocus = true) {
        const t = text;
        if (!t) return;
        sending = true;
        try {
            await api.post('/api/keyboard/type', { text: t });
            text = '';
            mirror = '';
            if (!keepFocus) notify('Texte envoyé', 'ok', 1400);
        } catch (e) { reportError(e); }
        finally { sending = false; }
    }

    /* Mode direct.
     *
     * La première version vidait le champ après chaque envoi : les lettres
     * disparaissaient sous les doigts, impossible de se relire ni de corriger.
     * On garde donc le texte affiché et on n'envoie que la *différence* avec ce qui
     * est déjà parti — un effacement devient un retour arrière, un ajout devient
     * la suite du texte.
     */
    let mirror = '';                     // ce que le PC a déjà reçu
    let flushTimer: number | null = null;

    async function flushDelta() {
        if (text === mirror) return;

        let common = 0;
        while (common < mirror.length && common < text.length
               && mirror[common] === text[common]) common++;

        const toDelete = mirror.length - common;
        const toAdd = text.slice(common);
        mirror = text;

        try {
            for (let i = 0; i < toDelete; i++) {
                await api.post('/api/keyboard/press', { key: 'backspace' });
            }
            if (toAdd) await api.post('/api/keyboard/type', { text: toAdd });
        } catch (e) {
            // En cas d'échec, on oublie ce qu'on croyait avoir envoyé : mieux vaut
            // renvoyer la phrase entière que laisser les deux textes diverger.
            mirror = '';
            reportError(e);
        }
    }

    function onInput() {
        if (!liveMode) return;
        if (flushTimer !== null) clearTimeout(flushTimer);
        flushTimer = window.setTimeout(flushDelta, 200);
    }

    function toggleLive() {
        liveMode = !liveMode;
        mirror = liveMode ? text : '';
        localStorage.setItem('kbdLive', liveMode ? 'on' : 'off');
    }

    const NAV = [
        { key: 'escape', label: 'Échap' }, { key: 'tab', label: 'Tab' },
        { key: 'backspace', label: 'Retour' }, { key: 'delete', label: 'Suppr' },
        { key: 'enter', label: 'Entrée' }, { key: 'space', label: 'Espace' },
    ];

    const SHORTCUTS = [
        { combo: 'ctrl+c', label: 'Copier' },  { combo: 'ctrl+v', label: 'Coller' },
        { combo: 'ctrl+x', label: 'Couper' },  { combo: 'ctrl+z', label: 'Annuler' },
        { combo: 'ctrl+y', label: 'Rétablir' },{ combo: 'ctrl+a', label: 'Tout sél.' },
        { combo: 'ctrl+s', label: 'Enregistrer' }, { combo: 'ctrl+w', label: 'Fermer' },
        { combo: 'alt+f4', label: 'Quitter' }, { combo: 'win+d', label: 'Bureau' },
        { combo: 'win+l', label: 'Verrouiller' }, { combo: 'ctrl+shift+escape', label: 'Gest. tâches' },
        { combo: 'alt+tab', label: 'Alt+Tab' }, { combo: 'win+tab', label: 'Win+Tab' },
        { combo: 'win+shift+s', label: 'Capture' }, { combo: 'win+e', label: 'Explorateur' },
    ];

    /* ------------------------------------------------- clavier physique en direct
     *
     * `e.code` désigne la *position* de la touche, pas le caractère imprimé dessus ;
     * les codes de balayage aussi. La correspondance est donc directe, et Windows
     * applique ensuite la disposition du PC : appuyer sur la touche « A » d'un
     * clavier AZERTY produit bien un « a », sans table de conversion.
     */
    const CODE_MAP: Record<string, string> = {
        ShiftLeft: 'shift', ShiftRight: 'shiftright',
        ControlLeft: 'ctrl', ControlRight: 'ctrlright',
        AltLeft: 'alt', AltRight: 'altright',
        MetaLeft: 'win', MetaRight: 'winright', ContextMenu: 'menu',
        Space: 'space', Enter: 'enter', NumpadEnter: 'enter',
        Backspace: 'backspace', Tab: 'tab', Escape: 'escape', CapsLock: 'capslock',
        Delete: 'delete', Insert: 'insert', Home: 'home', End: 'end',
        PageUp: 'pageup', PageDown: 'pagedown',
        ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right',
        Minus: 'minus', Equal: 'equal',
        BracketLeft: 'bracketleft', BracketRight: 'bracketright',
        Semicolon: 'semicolon', Quote: 'quote', Backquote: 'backquote',
        Backslash: 'backslash', Comma: 'comma', Period: 'period', Slash: 'slash',
    };

    function toKey(code: string): string | null {
        if (CODE_MAP[code]) return CODE_MAP[code];
        if (/^Key[A-Z]$/.test(code)) return code.slice(3).toLowerCase();
        if (/^Digit[0-9]$/.test(code)) return code.slice(5);
        if (/^F([1-9]|1[0-2])$/.test(code)) return code.toLowerCase();
        return null;
    }

    let capture = $state(false);
    let heldKeys = $state<string[]>([]);
    let captureBox: HTMLDivElement | undefined = $state();

    function onKeyDown(e: KeyboardEvent) {
        if (!capture) return;
        const key = toKey(e.code);
        if (!key) return;
        e.preventDefault();
        if (!heldKeys.includes(key)) heldKeys = [...heldKeys, key];
        keyDown(key);
    }

    function onKeyUp(e: KeyboardEvent) {
        if (!capture) return;
        const key = toKey(e.code);
        if (!key) return;
        e.preventDefault();
        heldKeys = heldKeys.filter(k => k !== key);
        keyUp(key);
    }

    function releaseHeld() {
        for (const k of heldKeys) keyUp(k);
        heldKeys = [];
    }

    function toggleCapture() {
        tap();
        capture = !capture;
        if (capture) {
            if (!inputReady()) notify('Canal direct fermé : ouvrez le pavé une fois.', 'error');
            captureBox?.focus();
        } else {
            releaseHeld();
        }
    }

    /* ------------------------------------------------------------- presse-papiers */

    /* Formules enregistrées.
     *
     * Adresse, identifiant, commande qu'on retape sans arrêt : les garder à portée
     * évite de les réécrire au clavier virtuel. Stockage local au téléphone — ce
     * sont des textes personnels, ils n'ont rien à faire sur le serveur.
     */
    interface Snippet { id: string; text: string }

    let snippets = $state<Snippet[]>(loadSnippets());
    let newSnippet = $state('');
    let managingSnippets = $state(false);

    function loadSnippets(): Snippet[] {
        try { return JSON.parse(localStorage.getItem('snippets') || '[]'); }
        catch { return []; }
    }

    function persistSnippets() {
        localStorage.setItem('snippets', JSON.stringify(snippets));
    }

    function addSnippet() {
        const value = newSnippet.trim();
        if (!value) return;
        tap();
        snippets = [...snippets, { id: String(Date.now()), text: value }];
        newSnippet = '';
        persistSnippets();
    }

    function removeSnippet(s: Snippet) {
        tap();
        snippets = snippets.filter(x => x.id !== s.id);
        persistSnippets();
    }

    async function sendSnippet(s: Snippet) {
        tap();
        try {
            await api.post('/api/keyboard/type', { text: s.text });
            notify('Envoyé', 'ok', 1200);
        } catch (e) { reportError(e); }
    }

    let pcClip = $state('');
    let toPc = $state('');
    let url = $state('');

    async function readClipboard() {
        tap();
        const d = await api.try<{ text: string }>('/api/clipboard');
        pcClip = d?.text ?? '';
        if (!pcClip) notify('Presse-papiers du PC vide', 'info', 1600);
    }

    async function sendClipboard() {
        tap();
        if (!toPc.trim()) return;
        try {
            await api.post('/api/clipboard', { text: toPc });
            notify('Copié dans le presse-papiers du PC', 'ok');
            toPc = '';
        } catch (e) { reportError(e); }
    }

    async function openLink() {
        tap();
        const value = url.trim();
        if (!value) return;
        const full = /^https?:\/\//i.test(value) ? value : 'https://' + value;
        try {
            await api.post('/api/open-url', { url: full });
            notify('Lien ouvert sur le PC', 'ok');
            url = '';
        } catch (e) { reportError(e); }
    }

    $effect(() => () => releaseHeld());

    const MEDIA = [
        { key: 'volumedown', icon: 'volume' as const, label: 'Baisser' },
        { key: 'volumemute', icon: 'mute' as const, label: 'Muet' },
        { key: 'volumeup', icon: 'volume' as const, label: 'Monter' },
        { key: 'prevtrack', icon: 'prev' as const, label: 'Précédent' },
        { key: 'playpause', icon: 'play' as const, label: 'Lecture' },
        { key: 'nexttrack', icon: 'next' as const, label: 'Suivant' },
    ];
</script>

<div class="card">
    <div class="card-head">
        <h3><Icon name="keyboard" size={16} /> Saisie</h3>
        <button class="live" class:on={liveMode} onclick={toggleLive}>
            {liveMode ? 'Direct' : 'Par blocs'}
        </button>
    </div>

    <textarea bind:value={text} oninput={onInput} rows="3"
              placeholder={liveMode ? 'La frappe part au fil de l’eau, le texte reste ici…'
                                    : 'Tapez, puis envoyez sur le PC…'}></textarea>

    <div class="send-row">
        <button class="primary" disabled={!text || sending}
                onclick={() => { tap(); sendText(false); }}>
            <Icon name="check" size={16} /> {liveMode ? 'Vider' : 'Envoyer'}
        </button>
        <button class="ghost" onclick={() => press('enter')}>Entrée</button>
        <button class="ghost" onclick={() => press('backspace')}>Retour</button>
    </div>
</div>

<div class="card">
    <div class="card-head">
        <h3><Icon name="keyboard" size={16} /> Clavier physique</h3>
        <button class="live" class:on={capture} onclick={toggleCapture}>
            {capture ? 'Capture active' : 'Activer'}
        </button>
    </div>
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div class="capture" class:on={capture} bind:this={captureBox}
         role="textbox" tabindex="0" aria-label="Zone de capture clavier"
         onkeydown={onKeyDown} onkeyup={onKeyUp} onblur={releaseHeld}>
        {#if heldKeys.length}
            <div class="held">
                {#each heldKeys as k (k)}<span>{k}</span>{/each}
            </div>
        {:else}
            <span class="ph">{capture ? 'Tapez — les touches partent telles quelles' : 'Capture désactivée'}</span>
        {/if}
    </div>
    <p class="note">
        Chaque touche est envoyée à l'appui et relâchée au relâchement : les
        raccourcis avec modificateurs maintenus fonctionnent. Cela suppose un
        <b>vrai clavier</b> relié au téléphone — le clavier virtuel d'iOS n'émet pas
        ces événements, utilisez pour lui la zone de saisie ci-dessus.
    </p>
</div>

<div class="card">
    <div class="card-head">
        <h3><Icon name="star" size={16} /> Formules</h3>
        <button class="live" class:on={managingSnippets}
                onclick={() => { tap(); managingSnippets = !managingSnippets; }}>
            {managingSnippets ? 'Terminé' : 'Gérer'}
        </button>
    </div>

    {#if snippets.length}
        <div class="snippets">
            {#each snippets as s (s.id)}
                <div class="snip-wrap">
                    <button class="snip" onclick={() => sendSnippet(s)}>{s.text}</button>
                    {#if managingSnippets}
                        <button class="snip-del" onclick={() => removeSnippet(s)} aria-label="Retirer">
                            <Icon name="x" size={11} />
                        </button>
                    {/if}
                </div>
            {/each}
        </div>
    {:else}
        <p class="note">
            Enregistrez les textes que vous retapez souvent — adresse, identifiant,
            commande — pour les envoyer d'un appui.
        </p>
    {/if}

    {#if managingSnippets}
        <div class="send-row">
            <input bind:value={newSnippet} placeholder="Nouveau texte à mémoriser"
                   onkeydown={(e) => { if (e.key === 'Enter') addSnippet(); }}>
            <button class="ghost" onclick={addSnippet}>
                <Icon name="plus" size={15} />
            </button>
        </div>
    {/if}
</div>

<div class="card">
    <h3><Icon name="clipboard" size={16} /> Presse-papiers</h3>
    <div class="send-row">
        <button class="ghost" onclick={readClipboard}>
            <Icon name="down" size={15} /> Lire celui du PC
        </button>
    </div>
    {#if pcClip}
        <textarea class="clip" readonly rows="3" value={pcClip}></textarea>
    {/if}
    <textarea bind:value={toPc} rows="2" placeholder="Texte à copier sur le PC…"></textarea>
    <div class="send-row">
        <button class="primary" disabled={!toPc.trim()} onclick={sendClipboard}>
            <Icon name="up" size={15} /> Copier sur le PC
        </button>
    </div>
</div>

<div class="card">
    <h3><Icon name="link" size={16} /> Ouvrir un lien sur le PC</h3>
    <input bind:value={url} placeholder="exemple.com/page"
           inputmode="url" autocomplete="off" autocapitalize="none" spellcheck="false">
    <div class="send-row">
        <button class="primary" disabled={!url.trim()} onclick={openLink}>
            <Icon name="external" size={15} /> Ouvrir
        </button>
    </div>
    <p class="note">Seuls les liens http et https sont acceptés.</p>
</div>

<div class="card">
    <h3><Icon name="pointer" size={16} /> Navigation</h3>
    <div class="arrows">
        <button class="key up" onclick={() => press('up')}><Icon name="up" size={18} /></button>
        <button class="key left" onclick={() => press('left')}><Icon name="left" size={18} /></button>
        <button class="key down" onclick={() => press('down')}><Icon name="down" size={18} /></button>
        <button class="key right" onclick={() => press('right')}><Icon name="right" size={18} /></button>
    </div>
    <div class="grid">
        {#each NAV as k}
            <button class="key" onclick={() => press(k.key)}>{k.label}</button>
        {/each}
    </div>
</div>

<div class="card">
    <h3><Icon name="cpu" size={16} /> Touches de fonction</h3>
    <div class="grid four">
        {#each Array(12) as _, i}
            <button class="key" onclick={() => press(`f${i + 1}`)}>F{i + 1}</button>
        {/each}
    </div>
</div>

<div class="card">
    <h3><Icon name="star" size={16} /> Raccourcis Windows</h3>
    <div class="grid">
        {#each SHORTCUTS as s}
            <button class="key" onclick={() => hotkey(s.combo)}>{s.label}</button>
        {/each}
    </div>
</div>

<div class="card">
    <h3><Icon name="volume" size={16} /> Multimédia</h3>
    <div class="grid three">
        {#each MEDIA as m}
            <button class="key media" onclick={() => press(m.key)}>
                <Icon name={m.icon} size={17} />
                <span>{m.label}</span>
            </button>
        {/each}
    </div>
</div>

<style>
    .card {
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 14px; margin-bottom: 12px;
    }
    h3 {
        display: flex; align-items: center; gap: 8px;
        font-family: var(--mono); font-size: 10.5px; letter-spacing: 0.12em; text-transform: uppercase; font-weight: 650; color: var(--text-dim);
        margin-bottom: 12px;
    }
    .card-head { font-family: var(--mono); display: flex; align-items: center; justify-content: space-between; }
    .card-head h3 { margin-bottom: 12px; }

    .live {
        font-size: 11px; font-weight: 600; padding: 5px 11px;
        border-radius: var(--r-sm); border: 1px solid var(--line);
        color: var(--text-dim); margin-bottom: 12px;
    }
    .live.on { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }

    textarea { resize: none; line-height: 1.45; }

    .send-row { display: flex; gap: 8px; margin-top: 10px; }
    .send-row button {
        flex: 1; padding: 12px 8px; border-radius: var(--r-sm);
        font-size: 13px; font-weight: 600;
        display: flex; align-items: center; justify-content: center; gap: 7px;
    }
    .primary { background: var(--accent); color: #fff; }
    .primary:disabled { opacity: 0.4; }
    .ghost { background: var(--bg-elev-2); border: 1px solid var(--line); color: var(--text-dim); }

    .capture {
        min-height: 54px;
        border-radius: var(--r-sm);
        border: 1px dashed var(--line);
        background: var(--bg-elev-2);
        display: flex; align-items: center; justify-content: center;
        padding: 10px; outline: none;
    }
    .capture.on { border-style: solid; border-color: var(--accent-line); background: var(--accent-soft); }
    .capture .ph { font-size: 11.5px; color: var(--text-faint); }
    .held { display: flex; flex-wrap: wrap; gap: 6px; justify-content: center; }
    .held span {
        font-size: 11px; font-weight: 700; padding: 4px 10px;
        border-radius: var(--r-sm); background: var(--accent); color: #fff;
    }

    .snippets { display: flex; flex-wrap: wrap; gap: 7px; }
    .snip-wrap { position: relative; max-width: 100%; }
    .snip {
        max-width: 100%; padding: 8px 13px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 12px;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .snip:active { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }
    .snip-del {
        position: absolute; top: -5px; right: -5px;
        width: 18px; height: 18px; border-radius: 50%;
        background: var(--danger); color: #fff;
        display: flex; align-items: center; justify-content: center;
    }

    .clip {
        background: var(--bg-elev-2); color: var(--text-dim);
        font-size: 12px; margin-bottom: 9px;
    }

    .note { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); line-height: 1.6; margin-top: 9px; }
    .note b { color: var(--text-dim); }

    .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; }
    .grid.four { grid-template-columns: repeat(4, 1fr); }
    .grid.three { grid-template-columns: repeat(3, 1fr); }

    .key {
        padding: 12px 4px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        font-size: 12px; font-weight: 550;
        display: flex; align-items: center; justify-content: center; gap: 5px;
    }
    .key:active { background: var(--accent-soft); border-color: var(--accent-line); }
    .key.media { flex-direction: column; gap: 5px; padding: 11px 4px; font-size: 10.5px; color: var(--text-dim); }

    .arrows {
        display: grid;
        grid-template-columns: repeat(3, 56px);
        grid-template-rows: repeat(2, 46px);
        gap: 7px; justify-content: center; margin-bottom: 12px;
    }
    .arrows .up    { grid-column: 2; grid-row: 1; }
    .arrows .left  { grid-column: 1; grid-row: 2; }
    .arrows .down  { grid-column: 2; grid-row: 2; }
    .arrows .right { grid-column: 3; grid-row: 2; }
</style>
