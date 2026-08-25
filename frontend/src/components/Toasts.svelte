<script lang="ts">
    import { toasts } from '../lib/state.svelte';
</script>

<div class="wrap">
    {#each toasts.items as t (t.id)}
        <div class="toast {t.kind}">{t.text}</div>
    {/each}
</div>

<style>
    .wrap {
        position: fixed; z-index: 60;
        left: 0; right: 0;
        top: calc(var(--safe-top) + var(--header-h) + 8px);
        display: flex; flex-direction: column; align-items: center; gap: 7px;
        pointer-events: none;
        padding: 0 14px;
    }
    .toast {
        max-width: 92%;
        background: var(--bg-elev-2);
        border: 1px solid var(--line);
        border-radius: var(--r-sm);
        padding: 8px 16px;
        font-size: 13px; font-weight: 550;
        box-shadow: 0 6px 22px rgba(0, 0, 0, 0.5);
        animation: pop 180ms cubic-bezier(0.2, 1.2, 0.4, 1);
    }
    .toast.ok    { border-color: rgba(52, 209, 126, 0.5); color: var(--ok); }
    .toast.error { border-color: rgba(255, 95, 87, 0.5);  color: var(--danger); }

    @keyframes pop { from { opacity: 0; transform: translateY(-8px) scale(0.96); } }
</style>
