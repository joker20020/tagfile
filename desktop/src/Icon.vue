<script setup lang="ts">
const paths: Record<string, string> = {
  brand: 'M3 12.5 12.5 3H19l2 2v6.5L11.5 21 3 12.5z M16.5 7.5h.01 M7.5 12.5l4 4',
  folder: 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  'folder-open': 'M3 17V7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v1 M5 19h13a2 2 0 0 0 1.8-1.2l2-5a1 1 0 0 0-.9-1.4H7a2 2 0 0 0-1.9 1.4L3 17a1.5 1.5 0 0 0 2 2z',
  'folder-plus': 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M12 10v6m-3-3h6',
  file: 'M6 3h8l4 4v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M14 3v5h4 M8 12h6m-6 4h6',
  image: 'M4 5h16v14H4z M8 10h.01 M4 17l5-4 3 2 4-5 4 5',
  link: 'M10 13a3 3 0 0 0 4.5.5l4-4a3.2 3.2 0 0 0-4.5-4.5l-2 2m2 4a3 3 0 0 0-4.5-.5l-4 4a3.2 3.2 0 0 0 4.5 4.5l2-2',
  tag: 'M3 4h8l9 9-7 7-9-9z M7.5 8h.01',
  tags: 'M3 4h8l9 9-7 7-9-9z M7.5 8h.01 M21 10l-6-6',
  device: 'M3 5h18v12H3z M8 21h8m-4-4v4',
  sparkles: 'M11 3l1.8 5.2L18 10l-5.2 1.8L11 17l-1.8-5.2L4 10l5.2-1.8z M19 13v6m-3-3h6M5 16v4m-2-2h4',
  activity: 'M3 12h4l3-7 4 14 3-7h4',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7v5l3 2',
  search: 'M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13z M16 16l4 4',
  plus: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  refresh: 'M20 7v5h-5 M4 17v-5h5 M6 8a7 7 0 0 1 12-2l2 4 M4 14l2 4a7 7 0 0 0 12-2',
  list: 'M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01',
  grid: 'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
  menu: 'M4 6h16M4 12h16M4 18h16',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  panel: 'M3 5h18v14H3z M14 5v14',
  'chevron-right': 'm9 6 6 6-6 6',
  'chevron-down': 'm6 9 6 6 6-6',
  'arrow-left': 'M20 12H4m6-6-6 6 6 6',
  'arrow-right': 'M4 12h16m-6-6 6 6-6 6',
  external: 'M13 5h6v6m0-6-8 8 M10 5H5v14h14v-5',
  check: 'm5 12 4 4 10-10',
  close: 'm6 6 12 12M18 6 6 18',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 11v5m0-8h.01',
  alert: 'M12 4 2.8 20h18.4z M12 10v4m0 3h.01',
  trash: 'M4 7h16M10 4h4m-8 3 1 13h10l1-13M10 10v6m4-6v6',
  copy: 'M9 9h11v11H9z M15 5H4v11',
  pencil: 'M4 16l12-12 4 4L8 20H4z M13 7l4 4',
  moon: 'M20 15a8.5 8.5 0 0 1-11-11 8.5 8.5 0 1 0 11 11z',
  sun: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19',
  shield: 'M12 22s7-3 7-10V5l-7-3-7 3v7c0 7 7 10 7 10z M9 12l2 2 4-4',
  cloud: 'M7 18a4 4 0 1 1 .7-7.9 5.5 5.5 0 0 1 10.5.9A3.5 3.5 0 0 1 18 18z',
  download: 'M12 4v12m-4-4 4 4 4-4 M5 17v3h14v-3',
  upload: 'M12 16V4m-4 4 4-4 4 4 M5 17v3h14v-3',
  settings: 'm12 3 2 .5 1 3 3.2.2 1.4 1.6-.6 3.2 1.8 2.5-.8 2-3 .8-1.5 2.8h-2.1l-2-2.4-3.1-.3-1.3-1.7.9-3-1.3-2.9 1.1-1.8 3.2-.4z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  map: 'm3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2z M9 3v16M15 5v16',
  globe: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M3 12h18 M12 3c5 5 5 13 0 18-5-5-5-13 0-18z',
  crosshair: 'M12 19a7 7 0 1 0 0-14 7 7 0 0 0 0 14z M12 2v5m0 10v5M2 12h5m10 0h5',
  calendar: 'M4 6h16v14H4z M8 3v5m8-5v5M4 10h16',
  sort: 'M4 6h11M4 11h8M4 16h5m8-5v9m-3-3 3 3 3-3',
  eye: 'M2 12s3-6 10-6 10 6 10 6-3 6-10 6-10-6-10-6z M12 14.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z',
  bolt: 'm13 2-8 12h6l-1 8 9-12h-6z',
  stop: 'M6 6h12v12H6z',
  undo: 'M9 5 4 10l5 5M4 10h10a5 5 0 0 1 0 10',
  layers: 'm12 3 9 5-9 5-9-5z M3 12l9 5 9-5m-18 4 9 5 9-5',
  grip: 'M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01',
}

defineProps<{ name: string }>()
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
       stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
    <path :d="paths[name] || paths.file" />
  </svg>
</template>
