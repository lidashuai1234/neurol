<script setup>
import { computed } from 'vue'
const props = defineProps({ text: { type: String, default: '' } })
const blocks = computed(() => {
  const result = []; let code = null
  for (const line of props.text.split('\n')) {
    if (line.trim().startsWith('```')) { if (code !== null) { result.push({ type: 'code', text: code.join('\n') }); code = null } else code = []; continue }
    if (code !== null) { code.push(line); continue }
    const heading = line.match(/^#{1,6}\s+(.*)/)
    const list = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/)
    result.push({ type: heading ? 'heading' : list ? 'list' : 'text', text: heading?.[1] ?? list?.[1] ?? line })
  }
  if (code !== null) result.push({ type: 'code', text: code.join('\n') })
  return result
})
const inline = text => text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean).map(s => ({ tag: s.startsWith('**') ? 'strong' : s.startsWith('`') ? 'code' : 'span', text: s.startsWith('**') ? s.slice(2,-2) : s.startsWith('`') ? s.slice(1,-1) : s }))
</script>
<template><div class="message-text"><template v-for="(block, i) in blocks" :key="i"><pre v-if="block.type === 'code'">{{ block.text }}</pre><div v-else :class="['text-line', block.type] "><span v-if="block.type === 'list'" class="list-dot">•</span><template v-for="(part,j) in inline(block.text)" :key="j"><component :is="part.tag">{{ part.text }}</component></template><br v-if="!block.text" /></div></template></div></template>
