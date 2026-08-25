<script lang="ts">
    import Icon from './components/Icon.svelte';
    import Drawer from './components/Drawer.svelte';
    import Toasts from './components/Toasts.svelte';
    import MiniPlayer from './components/MiniPlayer.svelte';
    import Lock from './components/Lock.svelte';

    import Home from './routes/Home.svelte';
    import Trackpad from './routes/Trackpad.svelte';
    import Keyboard from './routes/Keyboard.svelte';
    import Screen from './routes/Screen.svelte';
    import Apps from './routes/Apps.svelte';
    import Files from './routes/Files.svelte';
    import DiscordView from './routes/Discord.svelte';
    import System from './routes/System.svelte';
    import Music from './routes/Music.svelte';

    import { api, onSessionLost, onApiError } from './lib/api';
    import { openInput, closeInput } from './lib/input';
    import {
        session, nav, pc, notify, startMusic, musicRetry, music, type Route,
    } from './lib/state.svelte';
    import { tap } from './lib/haptics';

    /* Chaque section porte un accent, à la manière d'un jeton de syntaxe : on sait
       où l'on est avant d'avoir lu le titre. Le pavé et le clavier n'en ont pas —
       ce sont des outils, pas des contenus. */
    const TONES: Record<Route, string> = {
        home: 'home', music: 'music', screen: 'screen', apps: 'apps',
        files: 'files', system: 'system', discord: 'discord',
        trackpad: 'none', keyboard: 'none',
    };

    // Libellé de l'onglet : en minuscules, comme un nom de fichier.
    const TABS: Record<Route, string> = {
        home: 'accueil', trackpad: 'pavé', keyboard: 'clavier', screen: 'écran',
        apps: 'applications', files: 'fichiers', discord: 'discord',
        system: 'système', music: 'musique',
    };

    const TITLES: Record<Route, string> = {
        home: 'Accueil', trackpad: 'Pavé tactile', keyboard: 'Clavier',
        screen: 'Écran', apps: 'Applications', files: 'Fichiers',
        discord: 'Discord',
        system: 'Système', music: 'Musique',
    };

    onSessionLost(() => { session.locked = true; });
    onApiError((msg) => notify(msg, 'error'));

    async function boot() {
        const check = await api.try<{ ok: boolean }>('/api/auth/check');
        session.locked = !check?.ok;
        session.checked = true;
        if (session.locked) return;

        const info = await api.try<{ computer_name?: string }>('/api/system/info');
        if (info?.computer_name) pc.name = info.computer_name;

        startMusic();
    }

    $effect(() => { boot(); });

    // Le mini-lecteur est en position fixe au-dessus du contenu : les feuilles
    // ancrées en bas et la vue plein écran doivent connaître la place qu'il prend,
    // sinon leurs boutons passent dessous.
    //
    // On mesure sa hauteur réelle plutôt que de l'estimer : la barre de progression
    // ajoute deux pixels au-dessus de la rangée, et la version dépliée n'a pas de
    // hauteur fixe. Une constante approchée laissait le plein écran mordre sur le
    // lecteur de deux pixels — invisible, mais c'est le genre d'écart qui finit par
    // rendre un bouton inatteignable.
    $effect(() => {
        // Dépendances explicites : sans elles l'effet ne se rejouerait jamais, et
        // la mesure resterait celle du premier rendu — c'est-à-dire zéro, le
        // lecteur n'existant pas encore au montage.
        const present = !!music.now.title;
        void music.expanded;

        const player = present ? document.querySelector('.player') : null;
        if (!player) {
            document.documentElement.style.setProperty('--player-space', '0px');
            return;
        }
        const apply = () => {
            const h = player.getBoundingClientRect().height;
            // La zone de sécurité du bas est déjà comptée par les appelants :
            // on ne renvoie que ce que le lecteur occupe au-dessus d'elle.
            const safe = parseFloat(
                getComputedStyle(document.documentElement)
                    .getPropertyValue('--safe-bottom')) || 0;
            document.documentElement.style.setProperty(
                '--player-space', Math.max(0, Math.round(h - safe)) + 'px');
        };
        apply();
        const observer = new ResizeObserver(apply);
        observer.observe(player);
        return () => observer.disconnect();
    });

    // Le canal d'entrées n'est ouvert que là où il sert. Le laisser ouvert en
    // permanence maintiendrait une connexion inutile, que le téléphone coupe de
    // toute façon dès que l'écran s'éteint.
    $effect(() => {
        if (session.locked) { closeInput(); return; }
        if (nav.route === 'trackpad') openInput(() => (session.locked = true));
        else closeInput();
    });

    // Au retour au premier plan, iOS a coupé les connexions : on relance sans
    // attendre la temporisation, sinon l'application paraît figée quelques secondes.
    $effect(() => {
        const onVisible = () => {
            if (document.visibilityState !== 'visible' || session.locked) return;
            musicRetry();
            if (nav.route === 'trackpad') openInput(() => (session.locked = true));
        };
        document.addEventListener('visibilitychange', onVisible);
        return () => document.removeEventListener('visibilitychange', onVisible);
    });
</script>

{#if !session.checked}
    <div class="splash"><Icon name="laptop" size={30} /></div>
{:else if session.locked}
    <Lock />
{:else}
    <div class="shell" data-tone={TONES[nav.route]}>
        <!-- Barre d'onglet d'éditeur plutôt qu'en-tête d'application : le nom de
             la section à gauche, souligné de son accent, la machine à droite. -->
        <header>
            <button class="menu" onclick={() => { tap(); nav.drawer = true; }} aria-label="Menu">
                <Icon name="menu" size={17} />
            </button>
            <div class="tab">{TABS[nav.route]}</div>
            <div class="host">{pc.name}</div>
        </header>

        <main class:with-player={!!music.now.title} class:expanded={music.expanded}>
            {#if nav.route === 'home'}<Home />
            {:else if nav.route === 'trackpad'}<Trackpad />
            {:else if nav.route === 'keyboard'}<Keyboard />
            {:else if nav.route === 'screen'}<Screen />
            {:else if nav.route === 'apps'}<Apps />
            {:else if nav.route === 'files'}<Files />
            {:else if nav.route === 'discord'}<DiscordView />
            {:else if nav.route === 'system'}<System />
            {:else if nav.route === 'music'}<Music />
            {/if}
        </main>

        <MiniPlayer />
        <Drawer />
        <Toasts />
    </div>
{/if}

<style>
    .splash {
        height: 100%; display: flex; align-items: center; justify-content: center;
        color: var(--text-faint);
    }

    .shell { height: 100%; display: flex; flex-direction: column; }

    header {
        flex: none;
        height: calc(var(--safe-top) + var(--header-h));
        padding: var(--safe-top) 0 0;
        display: flex; align-items: stretch;
        background: var(--bg-elev);
        border-bottom: 1px solid var(--line);
    }

    .menu {
        width: 40px; flex: none;
        display: flex; align-items: center; justify-content: center;
        border-right: 1px solid var(--line);
        color: var(--text-faint);
        padding-left: var(--safe-left);
    }
    .menu:active { background: var(--bg-press); color: var(--text); }

    /* L'onglet actif : fond de la zone d'édition, trait d'accent au-dessus. */
    .tab {
        display: flex; align-items: center;
        padding: 0 14px;
        background: var(--bg);
        border-right: 1px solid var(--line);
        border-top: 2px solid var(--accent);
        margin-top: -1px;
        font-family: var(--mono);
        font-size: 12px;
        color: var(--text);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        max-width: 55%;
    }

    .host {
        margin-left: auto;
        display: flex; align-items: center;
        padding: 0 13px 0 10px;
        padding-right: calc(13px + var(--safe-right));
        font-family: var(--mono);
        font-size: 10.5px;
        color: var(--text-faint);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }

    main {
        flex: 1;
        overflow-y: auto;
        -webkit-overflow-scrolling: touch;
        padding: 13px calc(13px + var(--safe-right)) calc(20px + var(--safe-bottom))
                 calc(13px + var(--safe-left));
    }

    /* Le mini-lecteur flotte au-dessus du contenu : on réserve sa hauteur pour que
       la dernière ligne de chaque page reste atteignable. */
    main.with-player {
        padding-bottom: calc(var(--player-h) + var(--safe-bottom) + 20px);
    }
    main.with-player.expanded {
        padding-bottom: calc(var(--player-h) + var(--safe-bottom) + 190px);
    }
</style>
