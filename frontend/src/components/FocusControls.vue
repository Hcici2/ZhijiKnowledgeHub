<script setup lang="ts">
import { computed } from 'vue'
import { duration, type Run, type TimerDisplay } from '../timer'

const props = defineProps<{
  variant: 'strip' | 'row' | 'detail'
  run: Run
  display: TimerDisplay
  busy: boolean
}>()
defineEmits<{action:[verb:'pause'|'resume'|'stop'|'complete']; details:[]}>()
const paused = computed(() => props.run.state === 'paused')
const status = computed(() => paused.value ? '已暂停' : props.display.overtime > 0 ? '已超时' : '进行中')
const clock = computed(() => props.display.overtime || (props.display.remaining ?? props.display.work))
const label = computed(() => props.display.overtime > 0 ? '超时' : props.display.remaining === null ? '累计' : '剩余')
const time = (epoch:number) => new Date(epoch*1000).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false})
</script>

<template>
  <section class="focus-controls" :class="['focus-'+variant, {paused, overtime:display.overtime>0}]" :aria-label="variant==='strip'?'全局计时':'任务计时'">
    <div class="focus-info">
      <button v-if="variant==='strip'" class="focus-title" :title="run.title" @click="$emit('details')">{{run.title}}</button>
      <span class="focus-state">{{status}}</span>
      <span class="focus-mode">{{run.seconds?'倒计时':'正计时'}}</span>
      <span class="focus-digits"><small>{{label}}</small> {{duration(clock)}}</span>
    </div>
    <div v-if="display.percent!==null" class="focus-progress">
      <progress :max="100" :value="display.percent" aria-label="计时进度"></progress>
      <span>{{Math.floor(display.percent)}}%</span>
    </div>
    <div v-if="variant!=='strip'" class="focus-facts">
      <span>开始 {{time(run.start)}}</span><span v-if="run.seconds">计划 {{duration(run.seconds)}}</span>
      <span>有效用时 {{duration(display.work)}}</span>
      <span v-if="display.eta!==null">预计结束 {{time(display.eta)}}</span>
      <span v-else-if="paused && run.seconds">继续后更新预计结束</span>
    </div>
    <div class="focus-actions">
      <button type="button" :disabled="busy" @click="$emit('action',paused?'resume':'pause')">{{paused?'继续':'暂停'}}</button>
      <button type="button" :disabled="busy" @click="$emit('action','stop')">结束计时</button>
      <button class="finish" type="button" :disabled="busy" @click="$emit('action','complete')">完成任务</button>
      <button v-if="variant==='row'" type="button" @click="$emit('details')">时间详情</button>
    </div>
  </section>
</template>

<style scoped>
.focus-controls{--tint:var(--zh-accent);display:grid;gap:8px 16px;min-width:0;font-family:inherit;font-variant-numeric:tabular-nums;color:var(--zh-ink);align-items:center}
.focus-controls.paused{--tint:var(--zh-muted)}
.focus-controls.overtime{--tint:var(--zh-danger)}
.focus-info,.focus-actions,.focus-facts,.focus-progress{display:flex;align-items:center;gap:8px;min-width:0}
.focus-info,.focus-actions,.focus-facts{flex-wrap:wrap}
.focus-state{color:var(--tint);font-weight:650}.focus-state::before{content:"";display:inline-block;width:7px;height:7px;background:currentColor;border-radius:50%;margin-right:5px}
.focus-state,.focus-mode,.focus-digits small,.focus-facts,.focus-progress{font-size:12px}
.focus-mode,.focus-digits small,.focus-facts,.focus-progress{color:var(--zh-muted)}
.focus-digits{font-size:18px;font-weight:650;white-space:nowrap;line-height:1.25}.focus-digits small{font-weight:450}
.focus-controls button{font:inherit;font-size:13px;line-height:1.2;cursor:pointer;white-space:nowrap}
.focus-actions{gap:5px}.focus-actions button{background:var(--zh-panel);border:1px solid var(--zh-border);color:var(--zh-ink);border-radius:var(--zh-radius-sm,6px);padding:5px 9px;min-height:30px}
.focus-actions .finish{background:var(--zh-accent);border-color:var(--zh-accent);color:white}
.focus-actions button:hover:not(:disabled){box-shadow:inset 0 0 0 1px var(--zh-accent)}
.focus-controls button:focus-visible{outline:2px solid var(--zh-focus);outline-offset:2px}.focus-controls button:disabled{opacity:.55;cursor:wait}
.focus-title{overflow:hidden;text-overflow:ellipsis;text-align:left;max-width:min(23vw,280px);border:0;background:transparent;color:var(--zh-ink);font-weight:650!important;padding:3px 0}
.focus-progress progress{width:100%;min-width:0;appearance:none;height:5px;border:0;border-radius:4px;overflow:hidden;background:var(--zh-border)}
progress::-webkit-progress-bar{background:var(--zh-border)}progress::-webkit-progress-value{background:var(--tint);transition:width 140ms linear}progress::-moz-progress-bar{background:var(--tint)}
.focus-progress span{min-width:3ch;text-align:right}
.focus-row,.focus-detail{grid-column:1/-1;background:var(--zh-bg);border-inline-start:2px solid var(--tint);padding:10px 12px}
.focus-row .focus-progress,.focus-detail .focus-progress{max-width:440px}
.focus-facts{gap:4px 16px}.focus-row .focus-actions,.focus-detail .focus-actions{margin-top:2px}
.focus-strip{grid-template-columns:minmax(0,1fr) auto;gap:2px 10px;padding:5px 12px;background:var(--zh-panel);border-bottom:1px solid var(--zh-border)}
.focus-strip .focus-actions{grid-column:2;grid-row:1 / span 2}.focus-strip .focus-progress{grid-column:1;max-width:320px}.focus-strip .focus-digits{font-size:15px}
@media(max-width:650px){.focus-strip{padding:5px 8px;grid-template-columns:1fr}.focus-strip .focus-info{gap:5px;flex-wrap:nowrap}.focus-strip .focus-digits{margin-left:auto}.focus-title{max-width:32vw}.focus-strip .focus-actions{grid-row:auto;grid-column:1;justify-content:flex-end}.focus-actions button{min-height:34px}.focus-strip .focus-progress{max-width:none}}
@media(prefers-reduced-motion:reduce){progress::-webkit-progress-value{transition:none}}
</style>
