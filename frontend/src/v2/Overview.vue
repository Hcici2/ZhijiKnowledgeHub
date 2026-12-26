<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {duration,type Requester} from '../timer'
import {snapshot,type Insights} from './insights'
import {getLocalTodayStr,buildFullYearHeatmapGrid,buildSixWeekMonthGrid,formatLocalDate} from './utils/date'
import ZhIcon from './components/ZhIcon.vue'
import type {NavPage} from './types'
const props=defineProps<{mode:NavPage,request:Requester,revision:number}>()
const emit=defineEmits<{navigate:[id:NavPage],review:[day:string],calendar:[day:string],note:[],category:[value:string]}>()
const day=ref(getLocalTodayStr()),page=ref(1),query=ref(''),term=ref('')
const year=computed(()=>Number(day.value.slice(0,4))),month=computed(()=>Number(day.value.slice(5,7)))
const cells=computed(()=>buildSixWeekMonthGrid(year.value,month.value))
const heat=computed(()=>buildFullYearHeatmapGrid(year.value))
const data=ref<Insights>(),failed=ref(false),retry=ref(0),busy=ref(false)
const yearTotal=computed(()=>Object.values(data.value?.days||{}).reduce((a,b)=>a+b,0))
const listMode=ref(false)
function chooseMonth(delta:number){
  const date=new Date(year.value,month.value-1+delta,1,12)
  if(date.getFullYear()>999 && date.getFullYear()<9999)day.value=formatLocalDate(date)
}
watch([day,term,page,retry,()=>props.revision],async(_,prev,cleanup)=>{
  const control=new AbortController()
  cleanup(()=>control.abort())
  busy.value=true;failed.value=false
  if(prev[0]!==day.value||prev[1]!==term.value||prev[2]!==page.value)data.value=undefined
  try{
    const result=await snapshot(props.request,day.value,page.value,term.value,control.signal)
    if(!control.signal.aborted)data.value=result
  }catch{if(!control.signal.aborted)failed.value=true}
  finally{if(!control.signal.aborted)busy.value=false}
},{immediate:true})
function level(key:string){return 'lv-'+Math.min(4,data.value?.days[key]||0)}
</script>
<template>
<div class="page-home">
  <div class="welcome-bar">
    <div class="welcome-copy">
      <div class="welcome-title-row"><span class="welcome-mark"><ZhIcon :name="mode==='home'?'leaf':mode==='analytics'?'chart':'calendar'"/></span>
      <h1 class="page-title">{{mode==='home'?'今天，记录一点收获':mode==='analytics'?'成长数据':'个人复盘'}}</h1></div>
      <p class="page-subtitle">{{mode==='reviews'?'按日回看记录，继续未完成的思考。':mode==='analytics'?'按笔记归档日统计，回收站中的内容不计入。':new Date().toLocaleDateString('zh-CN',{dateStyle:'full'})}}</p>
    </div>
    <button class="zh-btn-primary" @click="emit('review',getLocalTodayStr())"><ZhIcon name="pen" :size="16"/>今日复盘</button>
  </div>
  <form v-if="mode==='reviews'" class="filter-strip" @submit.prevent="term=query.trim();page=1">
    <input v-model="query" type="search" aria-label="查找复盘" placeholder="查找复盘正文或日期" class="zh-input" maxlength="120" @search="!query&&(term='',page=1)"/>
    <button class="zh-btn-soft">搜索</button><button type="button" class="zh-btn-ghost" @click="query='';term='';page=1">清除</button>
    <button type="button" class="zh-icon-btn" aria-label="切换复盘视图" @click="listMode=!listMode"><ZhIcon :name="listMode?'grid':'list'"/></button>
    <input type="date" class="zh-input" :value="day" aria-label="指定回顾日期" @change="($event.target as HTMLInputElement).value && emit('review',($event.target as HTMLInputElement).value)"/>
  </form>
  <div v-if="failed" role="alert">读取未完成，请检查本机服务。<button class="zh-btn-soft" @click="retry++">重试</button></div>
  <p v-else-if="busy && !data">正在读取资料…</p>
  <template v-else-if="data">
    <template v-if="mode==='reviews'">
      <div class="cards-grid" :class="{flat:listMode}">
        <button v-for="r in data.reviews" :key="r.day" class="zh-card zh-card-interactive review-card" @click="emit('review',r.day)">
          <div class="card-top"><span class="zh-pill zh-pill-green">日复盘</span><time class="card-date">{{r.day}}</time></div>
          <h2 class="card-title">{{r.excerpt.split('\n')[0]?.replace(/^#+/,'').slice(0,32)}}</h2>
          <p class="card-excerpt">{{r.excerpt}}</p><div class="card-foot">{{r.size}} 字符 · 查看回顾 →</div>
        </button>
      </div>
      <p v-if="!data.reviews.length">{{term?'没有匹配的回顾':'还没有回顾，试试记录今天完成的事情。'}}</p>
      <div v-if="data.more||page>1" class="filter-strip"><button class="zh-btn-soft" :disabled="page===1" @click="page--">上一页</button>{{page}}<button class="zh-btn-soft" :disabled="!data.more" @click="page++">下一页</button></div>
    </template>
    <template v-if="mode==='home'">
      <section class="hero-grid">
        <article class="zh-card hero-card">
          <div class="hero-top"><div class="hero-kicker"><ZhIcon name="pen" :size="16"/>每日复盘</div><time class="hero-date-pill">{{day}}</time></div>
          <h2 class="hero-title" @click="emit('review',day)">{{data.featured?data.featured.split('\n')[0]?.replace(/^#+/,'').slice(0,36):'这一天，什么值得记住？'}}</h2>
          <p class="hero-excerpt">{{data.featured ? data.featured.split('\n').slice(1).join('\n') : '从一件完成的小事、一个新发现开始。也可以用提纲整理思路。'}}</p>
          <div class="hero-actions-box">
            <div class="actions-box-head"><strong class="actions-box-title">待办清单</strong><span class="actions-box-stat">{{data.taskCount-data.done}} 项待完成</span></div>
            <button class="action-row" v-for="(t,i) in data.tasks" :key="i" @click="emit('navigate','focus')"><ZhIcon name="clock" :size="15"/><span class="action-text">{{t.title}}</span><small>{{t.due_date}}</small></button>
            <p class="page-subtitle" v-if="!data.tasks.length">目前没有待完成的任务</p>
          </div>
          <div class="hero-footer"><button class="zh-btn-soft" @click="emit('navigate','reviews')">全部复盘 · {{data.total}}</button>
            <button class="zh-btn-primary" @click="emit('review',day)">{{data.featured?'查看复盘':'写下复盘'}} <ZhIcon name="arrow-right" :size="15"/></button></div>
        </article>
        <section class="zh-card calendar-card">
          <div class="cal-head"><div class="cal-nav"><button class="cal-step" aria-label="上个月" @click="chooseMonth(-1)">‹</button>
          <input aria-label="跳转年月" class="cal-title-btn" type="month" min="1000-01" max="9998-12" :value="day.slice(0,7)" @change="($event.target as HTMLInputElement).value && (day=($event.target as HTMLInputElement).value+'-01')"/>
          <button class="cal-step" aria-label="下个月" @click="chooseMonth(1)">›</button></div><button class="cal-today-btn" @click="day=getLocalTodayStr()">今天</button></div>
          <div class="cal-weekdays"><span v-for="d in '一二三四五六日'" :key="d">{{d}}</span></div>
          <div class="cal-grid"><button v-for="c in cells" :key="c.dateStr" :aria-label="c.dateStr" :aria-pressed="day===c.dateStr" class="cal-cell" :class="[level(c.dateStr),{'is-outside':!c.inCurrentMonth,'is-today':c.dateStr===getLocalTodayStr(),'is-selected':c.dateStr===day}]" @click="day=c.dateStr">{{c.day}}</button></div>
          <div class="cal-selected-box"><strong class="cal-selected-head">{{day}} · {{data.days[day]||0}} 条笔记</strong><button class="cal-mini-btn primary" @click="emit('calendar',day)">当天记录 →</button></div>
        </section>
      </section>
      <div class="bottom-grid">
        <button v-for="item in ([['knowledge','library','我的知识库',data.library.active+' 条知识'],['reviews','calendar','个人复盘',data.total+' 篇回顾'],['analytics','chart','成长数据',yearTotal+' 条年度记录']] as const)" :key="item[0]" class="zh-card zh-card-interactive topic-card" @click="emit('navigate',item[0])">
          <div class="topic-card-top"><span class="topic-icon"><ZhIcon :name="item[1]"/></span><ZhIcon name="arrow-right" :size="15"/></div>
          <strong class="topic-card-title">{{item[2]}}</strong><span class="topic-card-desc">{{item[3]}}</span>
        </button>
        <div class="zh-card promo-lavender-card"><div class="promo-top"><span class="promo-kicker">今日有效专注</span><ZhIcon name="timer"/></div>
          <div class="promo-timer-row"><b class="promo-clock tnum">{{duration(data.stats.day)}}</b><button class="promo-play-btn" aria-label="打开待办与专注" @click="emit('navigate','focus')"><ZhIcon name="arrow-right"/></button></div>
          <span class="promo-desc">本周 {{duration(data.stats.week)}}</span></div>
      </div>
    </template>
    <template v-if="mode==='analytics'">
      <section class="kpi-grid"><div class="zh-card kpi-card" v-for="k in [['知识总量',data.library.active],['复盘总量',data.total],['已完成 / 总任务',data.done+' / '+data.taskCount],['本月有效专注',duration(data.stats.month)]]" :key="k[0]">
        <div class="kpi-head">{{k[0]}}</div><strong class="kpi-value tnum">{{k[1]}}</strong></div></section>
      <section class="zh-card heatmap-card">
        <div class="heatmap-head"><h2 class="section-title">{{year}} 年 · {{yearTotal}} 条笔记</h2>
          <div class="filter-strip"><button class="cal-step" aria-label="上一年" @click="chooseMonth(-12)">‹</button>年度记录<button class="cal-step" aria-label="下一年" @click="chooseMonth(12)">›</button></div></div>
        <div class="heatmap-scroll"><div class="heatmap-cols"><div class="heatmap-col" v-for="(week,i) in heat.weeks" :key="i">
          <button v-for="c in week" :key="c.date" class="heat-cell" :class="level(c.date)" :disabled="!c.inYear" :title="c.date+' · '+(data.days[c.date]||0)+' 条'" :aria-label="c.date+' · '+(data.days[c.date]||0)+' 条'" @click="emit('calendar',c.date)"/>
        </div></div></div><p class="section-sub">颜色由浅至深为 0、1、2、3、4 条及以上。选择日期可查看当天记录。</p>
      </section>
      <section class="zh-card dist-card"><h2 class="section-title">全库分类 · 前八项</h2><div class="dist-bars">
        <button v-for="c in data.categories" :key="c.category" class="dist-row" @click="emit('category',c.category)"><span>{{c.category}}</span><span class="dist-track"><span class="dist-fill" :style="{display:'block',width:100*c.total/data.library.active+'%',background:'var(--zh-accent)'}"/></span>{{c.total}}</button></div>
        <p v-if="!data.categories.length">保存笔记后即可查看分类分布。</p>
      </section>
    </template>
  </template>
</div>
</template>
<style scoped>

.page-home {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.welcome-bar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.welcome-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.welcome-mark {
  width: 30px;
  height: 30px;
  border-radius: 10px;
  background: var(--zh-accent-soft);
  color: var(--zh-accent);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.page-title {
  font-size: var(--zh-title-xl);
  font-weight: 700;
  color: var(--zh-ink);
  letter-spacing: -0.01em;
  line-height: 1.25;
}

.page-subtitle {
  margin-top: 6px;
  font-size: 13px;
  color: var(--zh-muted);
}

.page-subtitle strong {
  color: var(--zh-ink-secondary);
  font-weight: 600;
}

.filter-strip {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

/* 中部 65 / 35 非对称双栏 */
.hero-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.72fr) minmax(308px, 1fr);
  gap: 20px;
  align-items: stretch;
}

.hero-card {
  padding: 26px 28px;
  background: var(--zh-grad-hero);
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.hero-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.hero-kicker {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--zh-accent-deep);
}

.hero-date-pill {
  padding: 4px 11px;
  border-radius: 999px;
  background: var(--zh-accent-soft);
  color: var(--zh-accent-deep);
  font-size: 12px;
  font-weight: 600;
}

.hero-title {
  font-size: 22px;
  font-weight: 700;
  line-height: 1.36;
  color: var(--zh-ink);
  cursor: pointer;
  transition: color 140ms ease;
}

.hero-title:hover {
  color: var(--zh-accent);
}

.hero-tags {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.hero-excerpt {
  font-size: 14px;
  line-height: 1.7;
  color: var(--zh-ink-secondary);
}

.hero-actions-box {
  margin-top: 2px;
  padding: 14px 17px;
  border-radius: 14px;
  background: var(--zh-field);
  border: 1px solid var(--zh-border);
}

.actions-box-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.actions-box-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--zh-ink);
}

.actions-box-title svg {
  color: var(--zh-accent);
}

.actions-box-stat {
  font-size: 12px;
  font-weight: 600;
  color: var(--zh-accent-deep);
  background: var(--zh-accent-soft);
  padding: 2px 8px;
  border-radius: 999px;
}

.actions-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.action-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13.5px;
  color: var(--zh-ink);
  cursor: pointer;
  user-select: none;
}

.action-row input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}

.custom-check {
  width: 18px;
  height: 18px;
  border-radius: 6px;
  border: 1.5px solid var(--zh-border-strong);
  background: var(--zh-panel);
  display: grid;
  place-items: center;
  flex-shrink: 0;
  color: var(--zh-on-accent);
  transition: all 140ms ease;
}

.action-row.done .custom-check {
  background: var(--zh-accent);
  border-color: var(--zh-accent);
}

.action-row.done .action-text {
  color: var(--zh-muted);
  text-decoration: line-through;
}

.hero-footer {
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--zh-divider);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.hero-meta {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 12.5px;
  color: var(--zh-muted);
  flex-wrap: wrap;
}

.hero-meta span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.hero-read-more {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: none;
  background: transparent;
  color: var(--zh-accent-deep);
  font-size: 13px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 8px;
  transition: background-color 140ms ease, transform 140ms ease;
}

.hero-read-more:hover {
  background: var(--zh-accent-soft);
  transform: translateX(2px);
}

/* 右侧月历打卡卡片 */
.calendar-card {
  padding: 20px 20px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.cal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cal-nav {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cal-head-right {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cal-today-btn {
  padding: 3px 8px;
  border-radius: 999px;
  border: 1px solid var(--zh-border);
  background: var(--zh-field);
  color: var(--zh-ink-secondary);
  font-size: 11px;
  font-weight: 600;
}

.cal-today-btn:hover {
  border-color: var(--zh-accent);
  color: var(--zh-accent-deep);
}

.cal-step {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  border: 1px solid var(--zh-border);
  background: var(--zh-field);
  color: var(--zh-ink-secondary);
  display: grid;
  place-items: center;
}

.cal-step:hover {
  background: var(--zh-hover);
  color: var(--zh-ink);
}

.cal-title {
  font-size: 14.5px;
  font-weight: 700;
  color: var(--zh-ink);
}

.streak-pill {
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--zh-accent-soft);
  color: var(--zh-accent-deep);
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}

.cal-weekdays {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  text-align: center;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--zh-muted);
}

.cal-grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 6px;
}

.cal-empty {
  height: 36px;
}

.cal-cell {
  position: relative;
  height: 36px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: var(--zh-tile-muted);
  color: var(--zh-ink-secondary);
  font-size: 12.5px;
  font-weight: 600;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  transition: transform 130ms ease, background-color 140ms ease, border-color 140ms ease;
}

.cal-cell:hover {
  transform: translateY(-1px);
  border-color: var(--zh-accent);
}

.cal-cell.lv-1 { background: var(--zh-heat-1); color: var(--zh-ink); }
.cal-cell.lv-2 { background: var(--zh-heat-2); color: var(--zh-ink); }
.cal-cell.lv-3 { background: var(--zh-heat-3); color: #ffffff; }
.cal-cell.lv-4 { background: var(--zh-heat-4); color: #ffffff; }

.cal-cell.is-future {
  background: transparent;
  border-color: var(--zh-border);
  color: var(--zh-subtle);
}

.cal-cell.is-today {
  background: var(--zh-accent) !important;
  color: var(--zh-on-accent) !important;
  box-shadow: 0 6px 14px -3px rgba(82, 163, 102, 0.45);
}

.cal-dot {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.78;
}

.cal-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 11.5px;
  color: var(--zh-muted);
}

.cal-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.lg-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}
.lg-dot.deep { background: var(--zh-heat-4); }
.lg-dot.note { background: var(--zh-heat-2); }
.lg-dot.empty { background: var(--zh-tile-muted); border: 1px solid var(--zh-border-strong); }

.cal-foot {
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--zh-divider);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--zh-muted);
}

/* 底部 4 列卡片 */
.bottom-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.topic-card {
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  cursor: pointer;
}

.topic-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.topic-icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: var(--zh-field);
  color: var(--zh-accent);
  display: grid;
  place-items: center;
}

.topic-card-kicker {
  font-size: 11.5px;
  color: var(--zh-muted);
  margin-top: 2px;
}

.topic-card-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--zh-ink);
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.topic-card-desc {
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--zh-ink-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.topic-card-tags {
  margin-top: auto;
  padding-top: 6px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.mini-tag {
  font-size: 11.5px;
  color: var(--zh-accent-deep);
  font-weight: 500;
}

/* 蓝紫弥散渐变卡 */
.promo-lavender-card {
  padding: 20px;
  background: var(--zh-grad-lavender);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.promo-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.promo-icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.72);
  color: #4f5bd5;
  display: grid;
  place-items: center;
}

[data-theme="dark"] .promo-icon {
  background: rgba(255, 255, 255, 0.1);
  color: #a8b4ff;
}

.promo-link-btn {
  border: none;
  background: transparent;
  font-size: 12px;
  font-weight: 600;
  color: #4f5bd5;
}

[data-theme="dark"] .promo-link-btn {
  color: #b7c1ff;
}

.promo-kicker {
  font-size: 12px;
  font-weight: 600;
  color: var(--zh-ink);
}

.promo-timer-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 2px 0;
}

.promo-clock {
  font-size: 26px;
  font-weight: 600;
  color: var(--zh-ink);
  letter-spacing: -0.025em;
  margin-left: -2px;
}

.promo-play-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 12px;
  border: none;
  border-radius: 999px;
  background: var(--zh-accent);
  color: var(--zh-on-accent);
  font-size: 12px;
  font-weight: 600;
  box-shadow: 0 4px 12px -2px rgba(82, 163, 102, 0.4);
}

.promo-desc {
  font-size: 12px;
  line-height: 1.55;
  color: var(--zh-ink-secondary);
}

.promo-copy-pill {
  margin-top: auto;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 11px;
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  font-size: 11.5px;
  color: var(--zh-ink-secondary);
  box-shadow: 0 4px 12px -4px rgba(34, 46, 112, 0.14);
}

.promo-copy-pill:hover:not(:disabled) {
  color: var(--zh-ink);
}

.promo-pill-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--zh-font-mono);
}

.space-overview-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: 14px;
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
}

.space-badge-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--zh-accent-ring);
  background: var(--zh-accent-soft);
  color: var(--zh-accent-deep);
  font-size: 12px;
  font-weight: 600;
}

.space-metrics {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.space-metric-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--zh-border);
  background: var(--zh-field);
  color: var(--zh-ink-secondary);
  font-size: 12px;
  transition: all 0.16s ease;
}

.space-metric-chip:hover {
  border-color: var(--zh-accent-ring);
  color: var(--zh-ink);
}

.space-metric-chip.warn {
  border-color: rgba(217, 119, 6, 0.35);
  background: rgba(245, 158, 11, 0.1);
  color: var(--zh-warning);
}

.inline-conflict-link {
  border: none;
  background: transparent;
  padding: 0 2px;
  color: var(--zh-warning);
  font-size: inherit;
  font-weight: 600;
  cursor: pointer;
}

.inline-conflict-link:hover {
  text-decoration: underline;
}

.cal-title-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  font-size: 16px;
  font-weight: 700;
  color: var(--zh-ink);
  transition: background-color 140ms ease, border-color 140ms ease;
}

.cal-title-btn:hover,
.cal-title-btn.active {
  background: var(--zh-accent-soft);
  border-color: var(--zh-accent-ring);
  color: var(--zh-accent-deep);
}

.ym-picker-card {
  margin-bottom: 12px;
  padding: 12px;
  border-radius: 14px;
  background: var(--zh-field);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ym-year-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13.5px;
  color: var(--zh-ink);
}

.ym-months-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
}

.ym-month-btn {
  height: 30px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--zh-panel);
  color: var(--zh-ink-secondary);
  font-size: 12px;
  font-weight: 500;
}

.ym-month-btn:hover {
  border-color: var(--zh-accent-ring);
  color: var(--zh-ink);
}

.ym-month-btn.active {
  background: var(--zh-accent);
  color: var(--zh-on-accent);
  font-weight: 700;
}

.cal-jump-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.cal-jump-input {
  flex: 1;
  height: 32px;
  font-size: 12px;
  padding: 0 10px;
}

.cal-jump-ok {
  height: 32px;
  padding: 0 12px;
  font-size: 12px;
}

.cal-cell.is-outside {
  opacity: 0.42;
}

.cal-cell.is-selected {
  outline: 2px solid var(--zh-accent);
  outline-offset: -2px;
  animation: zh-check-pop 240ms var(--zh-ease-tactile);
}

.cal-cell:active {
  transform: scale(0.92);
}

.action-row.done .custom-check {
  animation: zh-check-pop 280ms var(--zh-ease-tactile);
}

.cal-selected-box {
  margin-top: 12px;
  padding: 12px;
  border-radius: 12px;
  background: var(--zh-field);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cal-selected-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--zh-ink-secondary);
}

.cal-selected-head strong {
  color: var(--zh-ink);
}

.cal-selected-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.cal-mini-btn {
  flex: 1;
  min-width: 90px;
  height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  color: var(--zh-ink-secondary);
  font-size: 12px;
  font-weight: 500;
}

.cal-mini-btn.primary {
  background: var(--zh-accent-soft);
  border-color: var(--zh-accent-ring);
  color: var(--zh-accent-deep);
}

@media (max-width: 1220px) {
  .bottom-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 1024px) {
  .hero-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .bottom-grid {
    grid-template-columns: 1fr;
  }
  .hero-card {
    padding: 20px;
  }
}

.page-analytics {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.page-title {
  font-size: var(--zh-title-xl);
  font-weight: 700;
  color: var(--zh-ink);
}

.page-subtitle {
  margin-top: 4px;
  font-size: 13px;
  color: var(--zh-muted);
}

.year-select {
  display: inline-flex;
  align-items: center;
  height: 36px;
  padding: 0 14px;
  border-radius: var(--zh-radius-md);
  background: var(--zh-accent-soft);
  border: 1px solid rgba(82, 163, 102, 0.18);
}

.year-select select {
  border: none;
  outline: none;
  background: transparent;
  color: var(--zh-accent-deep);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}

.year-select option {
  background: var(--zh-panel);
  color: var(--zh-ink);
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.kpi-card {
  position: relative;
  overflow: hidden;
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.kpi-card::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 2px;
  background: linear-gradient(90deg, var(--zh-accent) 0%, transparent 82%);
  opacity: 0;
  transition: opacity 220ms var(--zh-ease-spring);
}

.kpi-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--zh-shadow-card-hover);
  border-color: var(--zh-accent-ring);
}

.kpi-card:hover::before {
  opacity: 1;
}

.kpi-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.kpi-icon {
  width: 28px;
  height: 28px;
  border-radius: 9px;
  background: var(--zh-accent-soft);
  color: var(--zh-accent);
  display: grid;
  place-items: center;
}

.kpi-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--zh-ink-secondary);
}

.kpi-value {
  font-size: 32px;
  font-weight: 600;
  color: var(--zh-ink);
  line-height: 1.12;
  letter-spacing: -0.025em;
  margin-left: -2px;
  margin-top: 4px;
}

.kpi-value span {
  font-size: 14px;
  font-weight: 600;
  color: var(--zh-muted);
}

.kpi-sub {
  font-size: 12px;
  color: var(--zh-muted);
}

.heatmap-card {
  padding: 22px 24px 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.heatmap-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.section-title {
  font-size: 16.5px;
  font-weight: 700;
  color: var(--zh-ink);
}

.section-sub {
  margin-top: 3px;
  font-size: 12.5px;
  color: var(--zh-muted);
}

.heatmap-legend {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--zh-muted);
}

.swatch {
  width: 12px;
  height: 12px;
  border-radius: 3.5px;
  display: inline-block;
}
.swatch.lv-0, .heat-cell.lv-0 { background: var(--zh-heat-0); }
.swatch.lv-1, .heat-cell.lv-1 { background: var(--zh-heat-1); }
.swatch.lv-2, .heat-cell.lv-2 { background: var(--zh-heat-2); }
.swatch.lv-3, .heat-cell.lv-3 { background: var(--zh-heat-3); }
.swatch.lv-4, .heat-cell.lv-4 { background: var(--zh-heat-4); }

.heatmap-scroll {
  overflow-x: auto;
  padding-bottom: 4px;
}

.heatmap-months {
  display: grid;
  gap: 4px;
  margin-bottom: 8px;
  font-size: 11px;
  color: var(--zh-muted);
  min-width: 740px;
}

.month-label {
  white-space: nowrap;
}

.heatmap-body {
  display: flex;
  gap: 8px;
  min-width: 740px;
}

.heatmap-weekdays {
  display: grid;
  grid-template-rows: repeat(7, 13px);
  gap: 4px;
  width: 16px;
  font-size: 11px;
  line-height: 13px;
  color: var(--zh-muted);
  align-items: center;
}

.heatmap-weekdays span {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 13px;
}

.heatmap-cols {
  flex: 1;
  display: grid;
  gap: 4px;
}

.heatmap-col {
  display: grid;
  grid-template-rows: repeat(7, 13px);
  gap: 4px;
}

.heat-cell {
  width: 100%;
  height: 13px;
  padding: 0;
  border: none;
  border-radius: 3.5px;
  transition: transform 110ms ease, outline 110ms ease;
}

.heat-cell:hover:not(.out-year) {
  transform: scale(1.25);
  outline: 2px solid var(--zh-accent);
  z-index: 2;
}

.heat-cell.out-year {
  opacity: 0;
  pointer-events: none;
}

.heatmap-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-height: 28px;
  font-size: 12.5px;
  color: var(--zh-muted);
  flex-wrap: wrap;
}

.hover-pill {
  padding: 3px 11px;
  border-radius: 999px;
  background: var(--zh-accent-soft);
  color: var(--zh-accent-deep);
}

.focus-today-chip {
  font-size: 12px;
  color: var(--zh-muted);
}

.bottom-analytics-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 18px;
}

.dist-card, .cloud-card {
  padding: 22px 24px;
  display: flex;
  flex-direction: column;
}

.dist-body {
  margin-top: 18px;
  display: flex;
  align-items: center;
  gap: 26px;
  flex-wrap: wrap;
}

.donut-wrap {
  position: relative;
  width: 144px;
  height: 144px;
  flex-shrink: 0;
}

.donut-svg {
  width: 100%;
  height: 100%;
}

.donut-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}

.donut-center strong {
  font-size: 18px;
  color: var(--zh-ink);
}

.donut-center span {
  font-size: 11.5px;
  color: var(--zh-muted);
}

.dist-bars {
  flex: 1;
  min-width: 220px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.dist-row {
  display: grid;
  grid-template-columns: 10px 68px minmax(80px, 1fr) 36px 40px;
  align-items: center;
  gap: 10px;
  border: none;
  background: transparent;
  padding: 4px 6px;
  border-radius: 9px;
  text-align: left;
}

.dist-row:hover {
  background: var(--zh-hover);
}

.dist-dot {
  width: 9px;
  height: 9px;
  border-radius: 3px;
}

.dist-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--zh-ink);
}

.dist-track {
  height: 8px;
  border-radius: 999px;
  background: var(--zh-field);
  overflow: hidden;
}

.dist-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
}

.dist-pct {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--zh-ink);
  text-align: right;
}

.dist-count {
  font-size: 12px;
  color: var(--zh-muted);
  text-align: right;
}

.cloud-card {
  background: var(--zh-grad-cloud);
}

.keyword-pills {
  margin-top: 22px;
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-content: center;
  flex: 1;
}

.kw-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 999px;
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  color: var(--zh-ink-secondary);
  font-size: 13px;
  font-weight: 500;
  box-shadow: 0 4px 14px -4px rgba(24, 52, 34, 0.08);
  transition: transform 140ms ease, color 140ms ease, border-color 140ms ease;
}

.kw-pill.lg {
  font-size: 14px;
  font-weight: 700;
  color: var(--zh-ink);
}

.kw-count {
  font-size: 11px;
  color: var(--zh-muted);
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--zh-field);
}

.kw-pill:hover {
  transform: translateY(-2px);
  color: var(--zh-accent-deep);
  border-color: var(--zh-accent);
}

.no-tags-hint {
  margin-top: 24px;
  font-size: 13px;
  color: var(--zh-muted);
}

@media (max-width: 1120px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .bottom-analytics-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 560px) {
  .kpi-grid {
    grid-template-columns: 1fr;
  }
}

.page-library {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.page-title {
  font-size: var(--zh-title-xl);
  font-weight: 700;
  color: var(--zh-ink);
  line-height: 1.25;
}

.page-subtitle {
  margin-top: 4px;
  font-size: 13px;
  color: var(--zh-muted);
}

.header-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.inline-search {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  width: 220px;
  padding: 0 12px;
  border-radius: var(--zh-radius-md);
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  color: var(--zh-muted);
  box-shadow: var(--zh-shadow-xs);
}

.inline-search input {
  border: none;
  outline: none;
  background: transparent;
  width: 100%;
  font-size: 13px;
  color: var(--zh-ink);
}

.view-switcher {
  display: inline-flex;
  padding: 3px;
  border-radius: var(--zh-radius-md);
  background: var(--zh-field);
  border: 1px solid var(--zh-border);
  gap: 2px;
}

.view-switcher button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: var(--zh-muted);
  font-size: 12.5px;
  font-weight: 500;
}

.view-switcher button.active {
  background: var(--zh-panel);
  color: var(--zh-accent-deep);
  font-weight: 600;
  box-shadow: var(--zh-shadow-xs);
}

.filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.period-tabs {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.active-tag-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--zh-accent);
  background: var(--zh-accent-soft);
  color: var(--zh-accent-deep);
  font-size: 12.5px;
  font-weight: 600;
}

.filter-selects {
  display: flex;
  align-items: center;
  gap: 8px;
}

.select-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 34px;
  padding: 0 12px;
  border-radius: 10px;
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  font-size: 12.5px;
  color: var(--zh-muted);
}

.select-pill select {
  border: none;
  outline: none;
  background: transparent;
  color: var(--zh-ink);
  font-weight: 600;
  font-size: 12.5px;
  cursor: pointer;
}

.select-pill option {
  background: var(--zh-panel);
  color: var(--zh-ink);
}

.cards-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
}

.review-card {
  padding: 22px;
  display: flex;
  flex-direction: column;
  gap: 11px;
  cursor: pointer;
  min-height: 236px;
}

.review-card.pinned {
  background: var(--zh-grad-hero);
}

.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.card-date {
  font-size: 12px;
  color: var(--zh-muted);
}

.card-title {
  font-size: 16.5px;
  font-weight: 700;
  line-height: 1.4;
  color: var(--zh-ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.card-excerpt {
  font-size: 13px;
  line-height: 1.65;
  color: var(--zh-ink-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.card-tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.tag-chip {
  padding: 3px 9px;
  border-radius: 999px;
  border: none;
  background: var(--zh-field);
  color: var(--zh-ink-secondary);
  font-size: 11.5px;
  font-weight: 500;
}

.tag-chip:hover {
  background: var(--zh-accent-soft);
  color: var(--zh-accent-deep);
}

.card-foot {
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--zh-divider);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--zh-muted);
}

.meta-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.list-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.list-row {
  padding: 18px 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  cursor: pointer;
}

.list-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.list-badges {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.list-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--zh-ink);
}

.list-excerpt {
  font-size: 13px;
  color: var(--zh-ink-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.list-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
  flex-shrink: 0;
}

.list-stat {
  font-size: 12px;
  color: var(--zh-muted);
}

.list-btns {
  display: flex;
  gap: 6px;
}

.timeline-wrap {
  display: flex;
  flex-direction: column;
  gap: 24px;
}

.timeline-month {
  font-size: 15px;
  font-weight: 700;
  color: var(--zh-ink);
  margin-bottom: 12px;
}

.timeline-items {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.timeline-item {
  display: flex;
  gap: 16px;
  cursor: pointer;
}

.timeline-rail {
  width: 18px;
  display: flex;
  flex-direction: column;
  align-items: center;
  position: relative;
}

.timeline-rail::after {
  content: '';
  position: absolute;
  top: 20px;
  bottom: -18px;
  width: 2px;
  background: var(--zh-divider);
}

.timeline-item:last-child .timeline-rail::after {
  display: none;
}

.timeline-dot {
  width: 12px;
  height: 12px;
  margin-top: 14px;
  border-radius: 50%;
  background: var(--zh-accent);
  box-shadow: 0 0 0 4px var(--zh-accent-soft);
  z-index: 1;
}

.timeline-card {
  flex: 1;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.timeline-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.timeline-card h3 {
  font-size: 16px;
  font-weight: 700;
  color: var(--zh-ink);
}

.timeline-card p {
  font-size: 13px;
  color: var(--zh-ink-secondary);
}

.pagination-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 6px;
  flex-wrap: wrap;
  gap: 12px;
}

.pagination-info {
  font-size: 12.5px;
  color: var(--zh-muted);
}

.pagination-controls {
  display: flex;
  align-items: center;
  gap: 6px;
}

.page-btn {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  color: var(--zh-ink-secondary);
  font-size: 13px;
  font-weight: 600;
  display: grid;
  place-items: center;
}

.page-btn:hover:not(:disabled) {
  background: var(--zh-hover);
  color: var(--zh-ink);
}

.page-btn.active {
  background: var(--zh-accent);
  border-color: var(--zh-accent);
  color: var(--zh-on-accent);
  box-shadow: 0 4px 12px -3px rgba(82, 163, 102, 0.4);
}

.save-filter-trigger {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 11px;
  border-radius: 999px;
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  color: var(--zh-ink-secondary);
  font-size: 12px;
  font-weight: 500;
}

.save-filter-trigger:hover {
  border-color: var(--zh-accent-ring);
  color: var(--zh-accent-deep);
}

.sub-filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.date-preset-row,
.saved-filters-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.date-chip {
  height: 27px;
  padding: 0 10px;
  border-radius: 999px;
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  color: var(--zh-ink-secondary);
  font-size: 12px;
}

.date-chip.active {
  background: var(--zh-accent-soft);
  border-color: var(--zh-accent-ring);
  color: var(--zh-accent-deep);
  font-weight: 600;
}

.date-range-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--zh-field);
  border: 1px solid var(--zh-border);
  font-size: 11.5px;
  color: var(--zh-ink-secondary);
}

.clear-inline-btn {
  border: none;
  background: transparent;
  color: var(--zh-muted);
  cursor: pointer;
}

.saved-label {
  font-size: 12px;
  color: var(--zh-muted);
}

.saved-pill {
  display: inline-flex;
  align-items: center;
  border-radius: 999px;
  border: 1px solid var(--zh-border);
  background: var(--zh-panel);
  overflow: hidden;
}

.saved-apply {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: none;
  background: transparent;
  padding: 4px 8px;
  font-size: 12px;
  color: var(--zh-ink-secondary);
}

.saved-act {
  border: none;
  border-left: 1px solid var(--zh-border);
  background: transparent;
  padding: 4px 6px;
  color: var(--zh-muted);
}

.inline-popover-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  font-size: 12.5px;
  color: var(--zh-ink-secondary);
}

.sm-input {
  height: 32px;
  padding: 0 10px;
  font-size: 12.5px;
  width: 150px;
}

.sm-input.wide {
  width: 260px;
}

.sm-btn {
  height: 32px;
  padding: 0 12px;
  font-size: 12px;
}

.err-hint {
  color: var(--zh-danger);
  font-size: 12px;
}

@media (max-width: 1120px) {
  .cards-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 680px) {
  .cards-grid {
    grid-template-columns: 1fr;
  }
  .inline-search {
    width: 100%;
  }
  .list-row {
    flex-direction: column;
    align-items: flex-start;
  }
}

.page-home{min-width:0}
.page-home button {font-family:inherit}
.page-home .topic-card,.review-card,.hero-actions-box .action-row{text-align:left;overflow-wrap:anywhere;min-width:0}
.hero-actions-box .action-row{width:100%;border:none;background:none;text-align:left}
.action-text{min-width:0;overflow-wrap:anywhere}
.hero-card,.calendar-card,.heatmap-card,.dist-card,.kpi-card{min-width:0;overflow-wrap:anywhere}
.hero-card .hero-excerpt{white-space:pre-line}
.flat{grid-template-columns:1fr}
.dist-bars .dist-row{border:0;background:none;display:grid;grid-template-columns:minmax(80px,1fr) 3fr 40px;gap:15px;overflow-wrap:anywhere;text-align:left}
.heatmap-cols{display:flex;min-width:660px;justify-content:space-between}
.heatmap-cols .heat-cell{padding:0;border:none;width:10px;height:10px}
.heat-cell:disabled{visibility:hidden}
.cal-title-btn{max-width:149px}
.page-home .filter-strip .zh-input{width:auto;max-width:100%}
@media(max-width:1140px){.page-home .hero-grid{grid-template-columns:1fr}.bottom-grid,.kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.bottom-grid,.kpi-grid,.cards-grid{grid-template-columns:1fr}.hero-card,.calendar-card,.heatmap-card{padding:16px}}
</style>
