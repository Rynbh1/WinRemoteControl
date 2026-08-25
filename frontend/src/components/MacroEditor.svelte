<script lang="ts">
    /* Éditeur de combo.
     *
     * Un combo est une suite d'étapes rejouée d'un appui. L'éditeur reste
     * volontairement plat : on choisit un type d'étape dans une palette, on règle
     * son unique paramètre, on ordonne. Pas de conditions ni de boucles — ce n'est
     * pas un langage, c'est un raccourci.
     */
    import Icon from './Icon.svelte';
    import { api } from '../lib/api';
    import { tap } from '../lib/haptics';
    import type { InstalledApp } from '../lib/types';
    import type { IconName } from '../lib/icons';

    export interface Step { type: string; [k: string]: any }
    export interface Macro { id: string; name: string; icon: string; steps: Step[] }

    interface Props { macro: Macro; onsave: (m: Macro) => void; oncancel: () => void }
    let { macro, onsave, oncancel }: Props = $props();

    let name = $state(macro.name);
    let icon = $state(macro.icon);
    let steps = $state<Step[]>(macro.steps.map(s => ({ ...s })));
    let picking = $state(false);
    let appPicker = $state<number | null>(null);
    let catalogue = $state<InstalledApp[]>([]);
    let search = $state('');

    const ICONS: IconName[] = ['star', 'play', 'volume', 'monitor', 'moon',
                               'lock', 'music', 'grid', 'power', 'clock'];

    const PALETTE: { type: string; label: string; icon: IconName; init: Step }[] = [
        { type: 'launch', label: 'Lancer un logiciel', icon: 'external',
          init: { type: 'launch', shortcut: '', name: '' } },
        { type: 'close', label: 'Fermer une application', icon: 'x',
          init: { type: 'close', exe: '' } },
        { type: 'hotkey', label: 'Raccourci clavier', icon: 'keyboard',
          init: { type: 'hotkey', combo: 'ctrl+s' } },
        { type: 'text', label: 'Écrire un texte', icon: 'list',
          init: { type: 'text', text: '' } },
        { type: 'volume', label: 'Régler le volume', icon: 'volume',
          init: { type: 'volume', level: 0.3 } },
        { type: 'mute', label: 'Couper le son', icon: 'mute',
          init: { type: 'mute', muted: true } },
        { type: 'display', label: "Mode d'affichage", icon: 'monitor',
          init: { type: 'display', mode: 'extend' } },
        { type: 'music', label: 'Musique', icon: 'music',
          init: { type: 'music', action: 'playpause' } },
        { type: 'url', label: 'Ouvrir un lien', icon: 'link',
          init: { type: 'url', url: 'https://' } },
        { type: 'lock', label: 'Verrouiller la session', icon: 'lock',
          init: { type: 'lock' } },
        { type: 'wait', label: 'Attendre', icon: 'clock',
          init: { type: 'wait', seconds: 2 } },
    ];

    const DISPLAY_MODES = [
        { value: 'internal', label: 'PC seul' }, { value: 'extend', label: 'Étendu' },
        { value: 'clone', label: 'Dupliqué' }, { value: 'external', label: 'Ext. seul' },
    ];
    const MUSIC_ACTIONS = [
        { value: 'playpause', label: 'Lecture / pause' },
        { value: 'next', label: 'Suivant' }, { value: 'prev', label: 'Précédent' },
    ];

    function addStep(entry: typeof PALETTE[number]) {
        tap();
        steps = [...steps, { ...entry.init }];
        picking = false;
    }

    function removeStep(i: number) {
        tap();
        steps = steps.filter((_, k) => k !== i);
    }

    function moveStep(i: number, delta: number) {
        const j = i + delta;
        if (j < 0 || j >= steps.length) return;
        tap();
        const copy = [...steps];
        [copy[i], copy[j]] = [copy[j], copy[i]];
        steps = copy;
    }

    async function openAppPicker(i: number) {
        tap();
        appPicker = i;
        if (!catalogue.length) {
            const d = await api.try<{ items: InstalledApp[] }>('/api/apps/installed');
            catalogue = d?.items ?? [];
        }
    }

    function chooseApp(app: InstalledApp) {
        tap();
        if (appPicker === null) return;
        const copy = [...steps];
        copy[appPicker] = { type: 'launch', shortcut: app.shortcut, name: app.name };
        steps = copy;
        appPicker = null;
        search = '';
    }

    const filtered = $derived(
        search.trim()
            ? catalogue.filter(a => a.name.toLowerCase().includes(search.trim().toLowerCase()))
            : catalogue);

    function label(step: Step) {
        const entry = PALETTE.find(p => p.type === step.type);
        return entry?.label ?? step.type;
    }

    function save() {
        tap();
        onsave({ ...macro, name: name.trim() || 'Combo', icon, steps });
    }
</script>

<div class="modal">
    <div class="editor">
        <div class="head">
            <h3>{macro.steps.length ? 'Modifier le combo' : 'Nouveau combo'}</h3>
            <button onclick={oncancel} aria-label="Fermer"><Icon name="x" size={18} /></button>
        </div>

        <div class="body">
            <input bind:value={name} placeholder="Nom du combo" maxlength="40">

            <div class="icons">
                {#each ICONS as ic}
                    <button class="ic" class:on={icon === ic} onclick={() => { tap(); icon = ic; }}>
                        <Icon name={ic} size={17} />
                    </button>
                {/each}
            </div>

            <h4>Étapes</h4>
            {#each steps as step, i (i)}
                <div class="step">
                    <div class="step-head">
                        <span class="num">{i + 1}</span>
                        <span class="lbl">{label(step)}</span>
                        <button onclick={() => moveStep(i, -1)} aria-label="Monter">
                            <Icon name="up" size={13} />
                        </button>
                        <button onclick={() => moveStep(i, 1)} aria-label="Descendre">
                            <Icon name="down" size={13} />
                        </button>
                        <button class="del" onclick={() => removeStep(i)} aria-label="Retirer">
                            <Icon name="x" size={13} />
                        </button>
                    </div>

                    {#if step.type === 'launch'}
                        <button class="field" onclick={() => openAppPicker(i)}>
                            {step.name || 'Choisir un logiciel…'}
                        </button>
                    {:else if step.type === 'close'}
                        <input bind:value={step.exe} placeholder="chrome.exe">
                    {:else if step.type === 'hotkey'}
                        <input bind:value={step.combo} placeholder="ctrl+shift+s"
                               autocapitalize="none" spellcheck="false">
                    {:else if step.type === 'text'}
                        <input bind:value={step.text} placeholder="Texte à écrire">
                    {:else if step.type === 'url'}
                        <input bind:value={step.url} placeholder="https://…"
                               inputmode="url" autocapitalize="none" spellcheck="false">
                    {:else if step.type === 'volume'}
                        <div class="inline">
                            <input type="range" min="0" max="100"
                                   value={Math.round((step.level ?? 0) * 100)}
                                   oninput={(e) => (step.level = +e.currentTarget.value / 100)}>
                            <b>{Math.round((step.level ?? 0) * 100)}%</b>
                        </div>
                    {:else if step.type === 'mute'}
                        <div class="choices">
                            <button class:on={step.muted} onclick={() => (step.muted = true)}>Couper</button>
                            <button class:on={!step.muted} onclick={() => (step.muted = false)}>Rétablir</button>
                        </div>
                    {:else if step.type === 'display'}
                        <div class="choices">
                            {#each DISPLAY_MODES as m}
                                <button class:on={step.mode === m.value}
                                        onclick={() => (step.mode = m.value)}>{m.label}</button>
                            {/each}
                        </div>
                    {:else if step.type === 'music'}
                        <div class="choices">
                            {#each MUSIC_ACTIONS as a}
                                <button class:on={step.action === a.value}
                                        onclick={() => (step.action = a.value)}>{a.label}</button>
                            {/each}
                        </div>
                    {:else if step.type === 'wait'}
                        <div class="inline">
                            <input type="range" min="1" max="30" value={step.seconds ?? 2}
                                   oninput={(e) => (step.seconds = +e.currentTarget.value)}>
                            <b>{step.seconds ?? 2} s</b>
                        </div>
                    {/if}
                </div>
            {:else}
                <p class="hint">Aucune étape. Ajoutez la première ci-dessous.</p>
            {/each}

            <button class="add" onclick={() => { tap(); picking = true; }}>
                <Icon name="plus" size={15} /> Ajouter une étape
            </button>
        </div>

        <div class="foot">
            <button onclick={oncancel}>Annuler</button>
            <button class="go" onclick={save}>Enregistrer</button>
        </div>
    </div>
</div>

{#if picking}
    <div class="modal top">
        <div class="picker">
            <div class="head">
                <h3>Type d'étape</h3>
                <button onclick={() => (picking = false)} aria-label="Fermer">
                    <Icon name="x" size={18} />
                </button>
            </div>
            <div class="picker-list">
                {#each PALETTE as entry (entry.type)}
                    <button class="prow" onclick={() => addStep(entry)}>
                        <Icon name={entry.icon} size={16} />
                        <span>{entry.label}</span>
                    </button>
                {/each}
            </div>
        </div>
    </div>
{/if}

{#if appPicker !== null}
    <div class="modal top">
        <div class="picker">
            <div class="head">
                <h3>Choisir un logiciel</h3>
                <button onclick={() => (appPicker = null)} aria-label="Fermer">
                    <Icon name="x" size={18} />
                </button>
            </div>
            <input bind:value={search} placeholder="Rechercher…"
                   autocapitalize="none" spellcheck="false">
            <div class="picker-list">
                {#each filtered.slice(0, 60) as app (app.shortcut)}
                    <button class="prow" onclick={() => chooseApp(app)}>
                        <Icon name="external" size={16} />
                        <span>{app.name}</span>
                    </button>
                {:else}
                    <p class="hint">Inventaire en cours…</p>
                {/each}
            </div>
        </div>
    </div>
{/if}

<style>
    .modal {
        position: fixed; inset: 0; z-index: 75;
        background: rgba(0, 0, 0, 0.65);
        display: flex; align-items: flex-end;
    }
    .modal.top { z-index: 78; }

    .editor, .picker {
        width: 100%; max-height: 88vh;
        display: flex; flex-direction: column;
        background: var(--bg-elev);
        border-top: 1px solid var(--line);
        border-radius: var(--r-lg) var(--r-lg) 0 0;
        animation: rise 220ms cubic-bezier(0.32, 0.72, 0, 1);
    }
    @keyframes rise { from { transform: translateY(40px); opacity: 0; } }

    .head {
        display: flex; align-items: center; justify-content: space-between;
        padding: 16px 16px 10px;
    }
    .head h3 { font-size: 15px; font-weight: 650; }
    .head button { color: var(--text-dim); display: flex; }

    .body { flex: 1; overflow-y: auto; padding: 0 16px 8px; }

    h4 { font-size: 11px; font-weight: 650; color: var(--text-faint);
         text-transform: uppercase; letter-spacing: 0.5px; margin: 16px 0 8px; }

    .icons { display: flex; gap: 7px; flex-wrap: wrap; margin-top: 10px; }
    .ic {
        width: 36px; height: 36px; border-radius: var(--r-sm);
        display: flex; align-items: center; justify-content: center;
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text-dim);
    }
    .ic.on { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }

    .step {
        background: var(--bg-elev-2); border: 1px solid var(--line);
        border-radius: var(--r-sm); padding: 9px 11px; margin-bottom: 7px;
    }
    .step-head { display: flex; align-items: center; gap: 8px; }
    .num {
        width: 20px; height: 20px; flex: none; border-radius: 50%;
        background: var(--accent-soft); color: var(--accent);
        display: flex; align-items: center; justify-content: center;
        font-size: 10.5px; font-weight: 700;
    }
    .lbl { flex: 1; min-width: 0; font-size: 12.5px; font-weight: 600;
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .step-head button {
        width: 24px; height: 24px; border-radius: var(--r-sm);
        display: flex; align-items: center; justify-content: center;
        color: var(--text-faint); border: 1px solid var(--line-soft);
    }
    .step-head .del { color: var(--danger); }

    .step input, .field { margin-top: 8px; font-size: 13px; }
    .field {
        width: 100%; text-align: left; padding: 10px 12px;
        border-radius: var(--r-sm); background: var(--bg-elev);
        border: 1px solid var(--line); color: var(--text);
    }

    .inline { display: flex; align-items: center; gap: 10px; margin-top: 8px; }
    .inline input { flex: 1; accent-color: var(--accent); }
    .inline b { font-size: 12px; font-variant-numeric: tabular-nums; min-width: 40px; text-align: right; }

    .choices { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .choices button { font-family: var(--mono); letter-spacing: 0.04em;
        padding: 7px 11px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 11.5px; font-weight: 600;
    }
    .choices button.on { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }

    .add {
        width: 100%; display: flex; align-items: center; justify-content: center; gap: 8px;
        padding: 11px; margin-top: 6px; border-radius: var(--r-sm);
        background: var(--accent-soft); border: 1px solid var(--accent-line);
        color: var(--accent); font-size: 12.5px; font-weight: 650;
    }

    .foot {
        display: flex; gap: 9px;
        padding: 12px 16px calc(14px + var(--safe-bottom) + var(--player-space));
        border-top: 1px solid var(--line-soft);
    }
    .foot button {
        flex: 1; padding: 12px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text); font-size: 13.5px; font-weight: 600;
    }
    .foot .go { background: var(--accent); border-color: var(--accent); color: #fff; }

    .picker { padding-bottom: calc(14px + var(--safe-bottom) + var(--player-space)); }
    .picker input { margin: 0 16px 10px; width: calc(100% - 32px); }
    .picker-list { overflow-y: auto; padding: 0 16px; }
    .prow {
        width: 100%; display: flex; align-items: center; gap: 11px;
        padding: 11px 6px; border-radius: var(--r-sm);
        font-size: 13.5px; text-align: left; color: var(--text-dim);
    }
    .prow:active { background: var(--bg-press); }
    .prow span { flex: 1; min-width: 0; color: var(--text);
                 white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .hint { font-family: var(--mono); font-size: 11.5px; color: var(--text-faint); line-height: 1.6; padding: 8px 2px; }
</style>
