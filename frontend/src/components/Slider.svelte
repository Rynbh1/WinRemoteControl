<script lang="ts">
    /* Curseur réellement manipulable au doigt.
     *
     * L'ancienne version utilisait un <input type=range> stylé : le pouce s'y
     * rate d'un rien, et une classe « désactivé » posée par erreur bloquait tout
     * le contrôle. Ici on gère les Pointer Events avec setPointerCapture — le
     * doigt garde le curseur même en sortant du tracé — et une simple pression
     * n'importe où positionne la valeur, ce qui rend la recherche dans un morceau
     * immédiate.
     *
     * touch-action:none est indispensable : sans lui, iOS interprète le glissement
     * comme un défilement de page et n'envoie jamais les événements de mouvement.
     */
    import { tap } from '../lib/haptics';

    interface Props {
        value: number;              // 0 → 1
        color?: string;
        height?: number;
        disabled?: boolean;
        onpreview?: (v: number) => void;
        oncommit?: (v: number) => void;
    }
    let {
        value, color = 'var(--accent)', height = 6,
        disabled = false, onpreview, oncommit,
    }: Props = $props();

    let el = $state<HTMLDivElement>();
    let dragging = $state(false);
    let local = $state(0);

    // Pendant le glissement, la valeur affichée est celle du doigt : sinon une mise
    // à jour venue du serveur ferait sauter le curseur sous le doigt.
    const shown = $derived(dragging ? local : value);

    function ratio(e: PointerEvent) {
        const r = el!.getBoundingClientRect();
        return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    }

    function down(e: PointerEvent) {
        if (disabled || !el) return;
        el.setPointerCapture(e.pointerId);
        dragging = true;
        local = ratio(e);
        onpreview?.(local);
        tap();
    }

    function move(e: PointerEvent) {
        if (!dragging) return;
        local = ratio(e);
        onpreview?.(local);
    }

    function up(e: PointerEvent) {
        if (!dragging) return;
        dragging = false;
        const v = ratio(e);
        try { el?.releasePointerCapture(e.pointerId); } catch { /* déjà relâché */ }
        oncommit?.(v);
    }
</script>

<div
    class="hit" class:disabled bind:this={el}
    onpointerdown={down} onpointermove={move}
    onpointerup={up} onpointercancel={up}
    role="slider" tabindex="0"
    aria-valuemin="0" aria-valuemax="100"
    aria-valuenow={Math.round(shown * 100)}
>
    <div class="track" style:height="{height}px">
        <div class="fill" style:width="{shown * 100}%" style:background={color}></div>
    </div>
    <div class="knob" class:big={dragging}
         style:left="{shown * 100}%" style:background={color}></div>
</div>

<style>
    /* Zone de préhension généreuse : la cible tactile fait 30 px de haut même si
       le tracé n'en fait que 6. */
    .hit {
        position: relative;
        padding: 12px 0;
        touch-action: none;
        cursor: pointer;
    }
    .hit.disabled { opacity: 0.4; pointer-events: none; }

    .track {
        background: var(--bg-press);
        border-radius: var(--r-sm);
        overflow: hidden;
    }

    .fill { height: 100%; border-radius: var(--r-sm); transition: width 60ms linear; }

    .knob {
        position: absolute;
        top: 50%;
        width: 14px; height: 14px;
        border-radius: 50%;
        transform: translate(-50%, -50%);
        box-shadow: 0 1px 5px rgba(0, 0, 0, 0.55);
        /* Le pouce doit atteindre le tracé, pas la pastille : sans cela, la
           pastille capturait le pointeur et le glissement ne démarrait jamais. */
        pointer-events: none;
        transition: width 90ms, height 90ms;
    }
    .knob.big { width: 20px; height: 20px; }
</style>
