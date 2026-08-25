<script lang="ts">
    import Icon from './Icon.svelte';
    import { nav, go, pc, type Route } from '../lib/state.svelte';
    import type { IconName } from '../lib/icons';
    import { tap } from '../lib/haptics';

    /* L'accent de chaque section est repris ici : le tiroir devient la légende
       du code couleur, et on repère une section à sa teinte avant de lire. */
    const ITEMS: { route: Route; label: string; icon: IconName; tone: string }[] = [
        { route: 'home',     label: 'Accueil',      icon: 'home',     tone: 'var(--green)' },
        { route: 'trackpad', label: 'Pavé tactile', icon: 'pointer',  tone: 'var(--text-dim)' },
        { route: 'keyboard', label: 'Clavier',      icon: 'keyboard', tone: 'var(--text-dim)' },
        { route: 'screen',   label: 'Écran',        icon: 'monitor',  tone: 'var(--cyan)' },
        { route: 'apps',     label: 'Applications', icon: 'grid',     tone: 'var(--green)' },
        { route: 'files',    label: 'Fichiers',     icon: 'folder',   tone: 'var(--yellow)' },
        { route: 'discord',  label: 'Discord',      icon: 'user',     tone: 'var(--purple)' },
        { route: 'system',   label: 'Système',      icon: 'sliders',  tone: 'var(--orange)' },
        { route: 'music',    label: 'Musique',      icon: 'music',    tone: 'var(--pink)' },
    ];

    // Fermeture au glissement vers la gauche.
    let startX = 0;
    function touchStart(e: TouchEvent) { startX = e.touches[0].clientX; }
    function touchMove(e: TouchEvent) {
        if (startX - e.touches[0].clientX > 55) { nav.drawer = false; startX = 1e9; }
    }
</script>

{#if nav.drawer}
    <button class="backdrop" aria-label="Fermer le menu"
            onclick={() => (nav.drawer = false)}></button>
{/if}

<nav class="drawer" class:open={nav.drawer}
     ontouchstart={touchStart} ontouchmove={touchMove}>
    <div class="head">
        <div class="pc">{pc.name}</div>
        <div class="sub">{pc.online ? 'connecté' : 'hors ligne'}</div>
    </div>

    <div class="items">
        {#each ITEMS as item (item.route)}
            <button class="item" class:active={nav.route === item.route}
                    style:--tone={item.tone}
                    onclick={() => { tap(); go(item.route); }}>
                <i class="rail"></i>
                <Icon name={item.icon} size={17} />
                <span>{item.label}</span>
            </button>
        {/each}
    </div>

    <div class="foot">winremote 2.0 · monokai spectrum</div>
</nav>

<style>
    .backdrop {
        position: fixed; inset: 0; z-index: 40;
        background: rgba(0, 0, 0, 0.55);
        backdrop-filter: blur(2px);
        border: none;
        animation: fade 160ms ease;
    }
    @keyframes fade { from { opacity: 0; } }

    .drawer {
        position: fixed; z-index: 41;
        top: 0; left: 0; bottom: 0;
        width: min(78vw, 268px);
        background: var(--bg-elev);
        border-right: 1px solid var(--line);
        display: flex; flex-direction: column;
        padding: calc(var(--safe-top) + 12px) 0 calc(var(--safe-bottom) + 12px);
        transform: translateX(-101%);
        transition: transform 200ms cubic-bezier(0.32, 0.72, 0, 1);
        will-change: transform;
    }
    .drawer.open { transform: none; }

    .head {
        padding: 4px 16px 14px;
        border-bottom: 1px solid var(--line-soft);
        margin-bottom: 8px;
    }
    .pc {
        font-family: var(--mono);
        font-size: 13px; font-weight: 500; color: var(--text);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .sub {
        font-family: var(--mono);
        font-size: 10.5px; color: var(--text-faint); margin-top: 3px;
        letter-spacing: 0.08em; text-transform: uppercase;
    }

    .items { flex: 1; overflow-y: auto; }

    /* Un filet d'accent à gauche marque la section active — la même mécanique
       qu'un point d'arrêt dans la gouttière d'un éditeur. */
    .item {
        width: 100%;
        display: grid;
        grid-template-columns: 2px 17px 1fr;
        align-items: center;
        gap: 12px;
        padding: 11px 16px 11px 0;
        color: var(--text-dim);
        font-size: 14px; font-weight: 500;
        text-align: left;
    }
    .rail { align-self: stretch; background: transparent; }
    .item:active { background: var(--bg-press); }
    .item.active { color: var(--tone); background: var(--bg); }
    .item.active .rail { background: var(--tone); }

    .foot {
        padding: 12px 16px 0;
        font-family: var(--mono);
        font-size: 10px; color: var(--text-faint);
        letter-spacing: 0.06em;
    }
</style>
