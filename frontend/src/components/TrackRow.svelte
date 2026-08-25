<script lang="ts">
    /* Ligne de titre, avec gestes de balayage.
     *
     * Sur un téléphone, ouvrir un menu pour ajouter un morceau à la file demande
     * trois appuis. Un balayage en demande zéro : vers la droite pour écouter
     * juste après, vers la gauche pour mettre à la suite. Le menu reste là pour
     * le reste (favoris, artistes), et pour qui préfère les boutons.
     */
    import Icon from './Icon.svelte';
    import { tap, bump } from '../lib/haptics';

    interface Props {
        title: string;
        subtitle: string;
        cover?: string;
        duration?: number;
        loved?: boolean;
        current?: boolean;
        swipeable?: boolean;
        onplay?: () => void;
        onmenu?: () => void;
        onnext?: () => void;
        onqueue?: () => void;
    }
    let {
        title, subtitle, cover = '', duration = 0, loved = false,
        current = false, swipeable = true,
        onplay, onmenu, onnext, onqueue,
    }: Props = $props();

    const THRESHOLD = 72;

    let dx = $state(0);
    let dragging = $state(false);
    let startX = 0;
    let startY = 0;
    let decided: 'none' | 'swipe' | 'scroll' = 'none';

    function down(e: PointerEvent) {
        if (!swipeable) return;
        startX = e.clientX;
        startY = e.clientY;
        decided = 'none';
        dragging = true;
    }

    function move(e: PointerEvent) {
        if (!dragging) return;
        const mx = e.clientX - startX;
        const my = e.clientY - startY;

        // On tranche une fois pour toutes : au-delà de quelques pixels, le geste
        // est soit un balayage soit un défilement, jamais les deux. Sans cela, la
        // liste tremblait dès qu'on la faisait défiler de travers.
        if (decided === 'none') {
            if (Math.abs(mx) > 10 && Math.abs(mx) > Math.abs(my)) {
                decided = 'swipe';
                (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
            } else if (Math.abs(my) > 10) {
                decided = 'scroll';
                dragging = false;
                return;
            }
        }
        if (decided !== 'swipe') return;
        e.preventDefault();
        // Résistance au-delà du seuil : on sent qu'on a atteint le déclenchement.
        dx = Math.abs(mx) > THRESHOLD
            ? Math.sign(mx) * (THRESHOLD + (Math.abs(mx) - THRESHOLD) * 0.25)
            : mx;
    }

    function up(e: PointerEvent) {
        if (!dragging) { dx = 0; return; }
        dragging = false;
        try { (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId); }
        catch { /* jamais capturé */ }

        const travelled = dx;
        dx = 0;
        if (decided !== 'swipe') return;

        if (travelled > THRESHOLD) { bump(); onnext?.(); }
        else if (travelled < -THRESHOLD) { bump(); onqueue?.(); }
    }

    function fmt(s: number) {
        if (!s) return '';
        return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    }
</script>

<div class="wrap">
    {#if swipeable}
        <div class="behind">
            <div class="hint left" class:on={dx > THRESHOLD}>
                <Icon name="next" size={15} /> Juste après
            </div>
            <div class="hint right" class:on={dx < -THRESHOLD}>
                À la suite <Icon name="plus" size={15} />
            </div>
        </div>
    {/if}

    <div class="row" class:dragging style:transform="translateX({dx}px)"
         onpointerdown={down} onpointermove={move}
         onpointerup={up} onpointercancel={up}>
        <button class="play" onclick={() => { tap(); onplay?.(); }}>
            <div class="thumb" class:current>
                {#if cover}<img src={cover} alt="" loading="lazy">
                {:else}<Icon name="music" size={14} />{/if}
            </div>
            <div class="meta">
                <div class="t" class:current>{title}</div>
                <div class="s">{subtitle}</div>
            </div>
        </button>
        {#if duration}<span class="dur">{fmt(duration)}</span>{/if}
        {#if onmenu}
            <button class="track-menu" class:loved onclick={() => { tap(); onmenu(); }}
                    aria-label="Actions">
                <Icon name={loved ? 'heart' : 'list'} size={15} />
            </button>
        {/if}
    </div>
</div>

<style>
    .wrap { position: relative; }

    .behind {
        position: absolute; inset: 0;
        display: flex; align-items: center; justify-content: space-between;
        padding: 0 14px; border-radius: var(--r-sm);
        background: var(--bg-elev-2);
    }
    .hint { font-family: var(--mono);
        display: flex; align-items: center; gap: 6px;
        font-size: 11px; font-weight: 650; color: var(--text-faint);
        transition: color 120ms;
    }
    .hint.on { color: var(--music); }

    .row {
        position: relative;
        display: flex; align-items: center; gap: 8px;
        padding: 5px 0;
        background: var(--bg);
        touch-action: pan-y;
    }
    .row.dragging { transition: none; }
    .row:not(.dragging) { transition: transform 180ms cubic-bezier(0.32, 0.72, 0, 1); }

    .play { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; text-align: left; }
    .play:active { opacity: 0.6; }

    .thumb {
        width: 42px; height: 42px; flex: none; border-radius: 7px; overflow: hidden;
        background: var(--bg-elev-2);
        display: flex; align-items: center; justify-content: center; color: var(--text-faint);
    }
    .thumb.current { box-shadow: 0 0 0 2px var(--music); }
    .thumb img { width: 100%; height: 100%; object-fit: cover; }

    .meta { flex: 1; min-width: 0; }
    .t { font-size: 13px; font-weight: 600;
         white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .t.current { color: var(--music); }
    .s { font-family: var(--mono); font-size: 11px; color: var(--text-faint); margin-top: 2px;
         white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .dur { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); font-variant-numeric: tabular-nums; }

    .track-menu {
        flex: none; width: 32px; height: 32px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
        color: var(--text-faint); border: 1px solid var(--line-soft);
    }
    .track-menu:active { background: var(--bg-press); color: var(--music); }
    .track-menu.loved { color: var(--music); border-color: rgba(255, 91, 110, 0.4); }
</style>
