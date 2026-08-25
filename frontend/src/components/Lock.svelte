<script lang="ts">
    /* Écran de couplage.
     *
     * Pavé numérique dessiné plutôt que champ de saisie : le clavier iOS
     * recouvrait la moitié de l'écran et faisait sauter la mise en page à chaque
     * ouverture.
     */
    import Icon from './Icon.svelte';
    import { api } from '../lib/api';
    import { session } from '../lib/state.svelte';
    import { tap, bump } from '../lib/haptics';

    let pin = $state('');
    let error = $state('');
    let busy = $state(false);

    async function submit(code: string) {
        busy = true;
        error = '';
        try {
            await api.post('/api/auth/login', { pin: code });
            bump();
            session.locked = false;
            pin = '';
            // Rechargement volontaire : c'est le moyen le plus sûr de repartir
            // d'un état propre, sockets comprises, après un changement de session.
            location.reload();
        } catch (e: any) {
            error = e?.message || 'Code incorrect';
            pin = '';
        } finally {
            busy = false;
        }
    }

    function press(d: string) {
        if (busy || pin.length >= 6) return;
        tap();
        pin += d;
        if (pin.length === 6) submit(pin);
    }

    function erase() { tap(); pin = pin.slice(0, -1); error = ''; }
</script>

<div class="lock">
    <div class="brand">
        <Icon name="laptop" size={34} />
        <h1>WinRemote</h1>
        <p>Saisissez le code affiché sur le PC</p>
    </div>

    <div class="dots" class:shake={error}>
        {#each Array(6) as _, i}
            <span class="dot" class:on={i < pin.length}></span>
        {/each}
    </div>

    <div class="err">{error}</div>

    <div class="pad">
        {#each ['1','2','3','4','5','6','7','8','9'] as d}
            <button class="key" onclick={() => press(d)}>{d}</button>
        {/each}
        <span></span>
        <button class="key" onclick={() => press('0')}>0</button>
        <button class="key ghost" onclick={erase} aria-label="Effacer">
            <Icon name="left" size={22} />
        </button>
    </div>
</div>

<style>
    .lock {
        height: 100%;
        display: flex; flex-direction: column;
        align-items: center; justify-content: center;
        gap: 18px;
        padding: calc(var(--safe-top) + 20px) 24px calc(var(--safe-bottom) + 24px);
    }
    .brand { text-align: center; color: var(--accent); display: grid; justify-items: center; gap: 8px; }
    h1 { font-size: 21px; font-weight: 700; color: var(--text); letter-spacing: -0.3px; }
    .brand p { font-size: 13px; color: var(--text-dim); font-weight: 400; }

    .dots { display: flex; gap: 13px; margin-top: 6px; }
    .dot {
        width: 12px; height: 12px; border-radius: 50%;
        border: 1.5px solid var(--text-faint);
        transition: background 120ms, border-color 120ms, transform 120ms;
    }
    .dot.on { background: var(--accent); border-color: var(--accent); transform: scale(1.12); }

    .shake { animation: shake 320ms; }
    @keyframes shake {
        20% { transform: translateX(-9px); } 40% { transform: translateX(9px); }
        60% { transform: translateX(-5px); } 80% { transform: translateX(5px); }
    }

    .err { min-height: 18px; font-size: 12.5px; color: var(--danger); }

    .pad {
        display: grid;
        grid-template-columns: repeat(3, 74px);
        gap: 14px;
    }
    .key {
        height: 62px;
        border-radius: 50%;
        background: var(--bg-elev);
        border: 1px solid var(--line);
        font-size: 23px; font-weight: 500;
        display: flex; align-items: center; justify-content: center;
    }
    .key:active { background: var(--bg-press); transform: scale(0.94); }
    .key.ghost { background: none; border-color: transparent; color: var(--text-dim); }
</style>
