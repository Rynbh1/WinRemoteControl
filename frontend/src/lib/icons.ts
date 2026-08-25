/* Jeu d'icônes embarqué (tracés au format lucide, grille 24×24).
 *
 * L'ancienne version chargeait toute la feuille FontAwesome depuis un CDN : une
 * requête vers Internet et environ 70 Ko avant que la moindre icône n'apparaisse,
 * alors que l'application ne sert que sur le réseau local. Ici les tracés sont
 * compilés dans le bundle, et seuls ceux réellement utilisés y figurent.
 *
 * `true` en second élément = tracé plein (au lieu du contour).
 */
export const ICONS = {
    menu:        ['M4 6h16M4 12h16M4 18h16'],
    home:        ['M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z'],
    pointer:     ['M3 3l7.07 16.97 2.51-7.39 7.39-2.51z'],
    keyboard:    ['M2 6h20v12H2z M6 10h.01 M10 10h.01 M14 10h.01 M18 10h.01 M8 14h8'],
    monitor:     ['M2 4h20v12H2z M8 20h8 M12 16v4'],
    grid:        ['M3 3h7v7H3z M14 3h7v7h-7z M14 14h7v7h-7z M3 14h7v7H3z'],
    sliders:     ['M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6'],
    music:       ['M9 18V5l12-2v13 M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z'],
    x:           ['M18 6 6 18 M6 6l12 12'],
    search:      ['M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M21 21l-4.35-4.35'],
    play:        ['M7 4l13 8-13 8z', true],
    pause:       ['M7 4h4v16H7z M13 4h4v16h-4z', true],
    prev:        ['M19 20 9 12l10-8z M5 19V5'],
    next:        ['M5 4l10 8-10 8z M19 5v14'],
    shuffle:     ['M16 3h5v5 M4 20 21 3 M21 16v5h-5 M15 15l6 6 M4 4l5 5'],
    repeat:      ['M17 1l4 4-4 4 M3 11V9a4 4 0 0 1 4-4h14 M7 23l-4-4 4-4 M21 13v2a4 4 0 0 1-4 4H3'],
    volume:      ['M11 5 6 9H2v6h4l5 4z M15.54 8.46a5 5 0 0 1 0 7.07 M19.07 4.93a10 10 0 0 1 0 14.14'],
    mute:        ['M11 5 6 9H2v6h4l5 4z M22 9l-6 6 M16 9l6 6'],
    left:        ['M15 18l-6-6 6-6'],
    right:       ['M9 18l6-6-6-6'],
    up:          ['M18 15l-6-6-6 6'],
    down:        ['M6 9l6 6 6-6'],
    power:       ['M12 2v10 M18.36 6.64a9 9 0 1 1-12.73 0'],
    lock:        ['M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4'],
    moon:        ['M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z'],
    trash:       ['M3 6h18 M8 6V4h8v2 M19 6l-1 14H6L5 6'],
    refresh:     ['M21 12a9 9 0 1 1-2.64-6.36L21 8 M21 3v5h-5'],
    plus:        ['M12 5v14 M5 12h14'],
    check:       ['M20 6 9 17l-5-5'],
    laptop:      ['M4 5h16v11H4z M2 20h20'],
    wifi:        ['M5 12.55a11 11 0 0 1 14 0 M8.5 16.05a6 6 0 0 1 7 0 M12 20h.01 M1.42 9a16 16 0 0 1 21.16 0'],
    cpu:         ['M6 6h12v12H6z M9 9h6v6H9z M9 1v3 M15 1v3 M9 20v3 M15 20v3 M1 9h3 M1 15h3 M20 9h3 M20 15h3'],
    external:    ['M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6 M15 3h6v6 M10 14 21 3'],
    pin:         ['M12 17v5 M9 10.76V4h6v6.76l3 3.24H6z'],
    heart:       ['M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78L12 21.23l8.84-8.84a5.5 5.5 0 0 0 0-7.78z'],
    list:        ['M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01'],
    back:        ['M19 12H5 M12 19l-7-7 7-7'],
    battery:     ['M2 7h16v10H2z M22 11v2'],
    disk:        ['M2 12h20 M5.45 5.11 2 12v6h20v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z M6 16h.01 M10 16h.01'],
    sun:         ['M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10z M12 1v2 M12 21v2 M4.22 4.22l1.42 1.42 M18.36 18.36l1.42 1.42 M1 12h2 M21 12h2 M4.22 19.78l1.42-1.42 M18.36 5.64l1.42-1.42'],
    clock:       ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 6v6l4 2'],
    memory:      ['M3 8h18v9H3z M7 17v3 M12 17v3 M17 17v3 M7 8V5 M12 8V5 M17 8V5'],
    star:        ['M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01z'],
    album:       ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z'],
    folder:      ['M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2z'],
    user:        ['M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z'],
    gamepad:     ['M6 12h4 M8 10v4 M15 13h.01 M18 11h.01 M17.32 5H6.68a4 4 0 0 0-3.98 3.59C2.6 9.42 2 14.46 2 16a3 3 0 0 0 3 3c1 0 1.5-.5 2-1l1.41-1.41A2 2 0 0 1 9.83 16h4.34a2 2 0 0 1 1.41.59L17 18c.5.5 1 1 2 1a3 3 0 0 0 3-3c0-1.54-.6-6.58-.68-7.26A4 4 0 0 0 17.32 5z'],
    clipboard:   ['M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2 M9 2h6v4H9z'],
    link:        ['M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71 M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71'],
} as const;

export type IconName = keyof typeof ICONS;
