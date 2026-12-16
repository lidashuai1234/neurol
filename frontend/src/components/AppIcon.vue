<script setup>
defineProps({ name: String, size: { default: 20 } })
const paths = {
 trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5m4-5v5',
 chat: 'M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8v.5Z',
 book: 'M4 3h6a3 3 0 0 1 3 3v15a4 4 0 0 0-4-2H4V3Zm16 0h-4a3 3 0 0 0-3 3v15a4 4 0 0 1 4-2h3V3Z',
 trace: 'M6 3v12a4 4 0 0 0 4 4h7M6 8h10M3 3h6M16 5l3 3-3 3M17 16l3 3-3 3',
 chart: 'M4 4v16h17M8 15l4-6 4 3 5-8',
 flask: 'M9 3h6M10 3v7L5 19a1 1 0 0 0 1 2h12a1 1 0 0 0 1-2l-5-9V3M8 15h8',
 plus: 'M12 5v14M5 12h14', send: 'm12 19 0-14M6 11l6-6 6 6',
 refresh: 'M20 7v5h-5M4 17v-5h5M6.1 6a8 8 0 0 1 13.5 3M4.4 15A8 8 0 0 0 18 18',
 download: 'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 upload: 'M12 16V4m-5 5 5-5 5 5M4 16v5h16v-5',
 chevron: 'm9 5 7 7-7 7', close: 'm6 6 12 12M6 18 18 6',
 menu: 'M4 6h16M4 12h16M4 18h16', copy: 'M9 9h12v12H9zM15 9V3H3v12h6',
 bolt: 'm13 2-9 12h7l-1 8 10-12h-7l0-8Z',
 shield: 'm12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Zm-4 9 3 3 5-6',
 pulse: 'M2 12h5l3-7 4 14 3-7h5',
 pill: 'M8.5 5.5a5 5 0 0 1 7 0l3 3a5 5 0 0 1-7 7l-3-3a5 5 0 0 1 0-7ZM9 13l7-7',
 calendar: 'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 3v4m10-4v4M3 10h18m-13 5 3 3 5-5',
 code: 'm8 7-5 5 5 5m8-10 5 5-5 5m-3-14-2 18',
 check: 'm5 12 4 4L19 6', search: 'M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z'
}
</script>
<template><svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name] || paths.chat" /></svg></template>
