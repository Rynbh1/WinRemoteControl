<script lang="ts">
    /* Courbe d'historique.
     *
     * Deux barres figées ne disent pas si la machine monte en charge ou redescend.
     * Un SVG suffit ici : pas de bibliothèque de graphiques pour tracer une ligne.
     */
    interface Props { values: number[]; color?: string; height?: number; max?: number; }
    let { values, color = 'var(--accent)', height = 44, max = 100 }: Props = $props();

    const path = $derived((() => {
        if (values.length < 2) return '';
        const n = values.length;
        return values
            .map((v, i) => {
                const x = (i / (n - 1)) * 100;
                const y = 100 - Math.max(0, Math.min(max, v)) / max * 100;
                return `${i === 0 ? 'M' : 'L'}${x.toFixed(2)},${y.toFixed(2)}`;
            })
            .join(' ');
    })());

    const area = $derived(path ? `${path} L100,100 L0,100 Z` : '');
</script>

<svg viewBox="0 0 100 100" preserveAspectRatio="none" style:height="{height}px" aria-hidden="true">
    {#if path}
        <path d={area} fill={color} opacity="0.14" />
        <path d={path} fill="none" stroke={color} stroke-width="1.6"
              vector-effect="non-scaling-stroke" stroke-linejoin="round" />
    {/if}
</svg>

<style>
    svg { width: 100%; display: block; }
</style>
