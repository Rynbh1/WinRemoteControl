<script lang="ts">
    import { ICONS, type IconName } from '../lib/icons';

    interface Props { name: IconName; size?: number; stroke?: number; }
    let { name, size = 20, stroke = 1.9 }: Props = $props();

    const entry = $derived(ICONS[name] as readonly [string, boolean?]);
</script>

<svg
    width={size} height={size} viewBox="0 0 24 24"
    fill={entry[1] ? 'currentColor' : 'none'}
    stroke={entry[1] ? 'none' : 'currentColor'}
    stroke-width={stroke} stroke-linecap="round" stroke-linejoin="round"
    aria-hidden="true"
>
    <path d={entry[0]} />
</svg>

<style>
    svg { display: block; flex: none; }
</style>
