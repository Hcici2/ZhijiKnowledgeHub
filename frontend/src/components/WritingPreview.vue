<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { documentBlocks } from '../documentBlocks'

const props = defineProps<{ text: string }>()
const blocks = computed(() => documentBlocks(props.text))
const allowed = ref(new Set<string>())
const failed = ref(new Set<string>())
watch(() => props.text, () => { allowed.value.clear(); failed.value.clear() })
function imageHost(src: string) { return new URL(src).host }
function loadImage(src: string) {
  failed.value.delete(src)
  allowed.value.add(src)
}
</script>

<template>
  <section class="writing-preview" aria-label="笔记正文">
    <template v-for="(block, index) in blocks" :key="index">
      <component :is="'h' + block.level" v-if="block.kind === 'heading'" :data-heading="block.anchor" tabindex="-1">{{ block.text }}</component>
      <component :is="block.kind" v-else-if="block.kind === 'ol' || block.kind === 'ul'">
        <li v-for="(item, i) in block.items" :key="i" :value="item.number" :class="{ task: item.checked !== undefined }">
          <input v-if="item.checked !== undefined" type="checkbox" :checked="item.checked" disabled aria-label="任务状态" />{{ item.text }}
        </li>
      </component>
      <pre v-else-if="block.kind === 'code'"><code>{{ block.text }}</code></pre>
      <blockquote v-else-if="block.kind === 'quote'">{{ block.text }}</blockquote>
      <figure v-else-if="block.kind === 'image'">
        <button v-if="failed.has(block.src)" type="button" @click="loadImage(block.src)">图片加载失败 · 重试{{ block.alt ? '：' + block.alt : '' }}</button>
        <button v-else-if="block.external && !allowed.has(block.src)" type="button" @click="loadImage(block.src)">加载外部图片 · {{ imageHost(block.src) }}</button>
        <img v-else :src="block.src" :alt="block.alt" loading="lazy" referrerpolicy="no-referrer" @error="failed.add(block.src)" />
      </figure>
      <p v-else-if="block.kind === 'paragraph'">{{ block.text }}</p>
    </template>
  </section>
</template>

<style scoped>
.writing-preview { min-width: 0; white-space: normal; overflow-wrap: anywhere; }
.writing-preview > * { margin: 0; }
.writing-preview > * + * { margin-block-start: 1em; }
.writing-preview :is(p, li, blockquote) { white-space: pre-wrap; }
.writing-preview [data-heading] { font-weight: 650; line-height: 1.4; scroll-margin-block-start: 18px; }
.writing-preview > * + [data-heading] { margin-block-start: 1.55em; }
.writing-preview [data-heading] + * { margin-block-start: .45em; }
.writing-preview h1 { font-size: 1.6em; }
.writing-preview h2 { font-size: 1.35em; }
.writing-preview h3 { font-size: 1.16em; }
.writing-preview :is(h4,h5,h6) { font-size: 1em; }
.writing-preview :is(ol,ul) { padding-inline-start: 1.7em; }
.writing-preview li + li { margin-block-start: .28em; }
.writing-preview li::marker { color: var(--zh-muted); }
.task { list-style: none; }
.task input { margin-inline: -1.4em .4em; accent-color: var(--zh-accent); }
.writing-preview blockquote { border-inline-start: 3px solid var(--zh-accent); background: var(--zh-field); color: var(--zh-muted); padding: .55em 1em; }
.writing-preview pre { padding: 1em; border-radius: var(--zh-radius-sm); background: var(--zh-field); overflow: auto; white-space: pre; font: .9em/1.6 Consolas, monospace; }
.writing-preview figure img { display: block; max-inline-size: 100%; height: auto; border-radius: var(--zh-radius-sm); }
.writing-preview figure button { padding: 7px 12px; color: var(--zh-accent); background: var(--zh-field); border: 1px solid var(--zh-border); border-radius: var(--zh-radius-sm); overflow-wrap: anywhere; }
</style>
