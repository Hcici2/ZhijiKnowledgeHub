<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import ZhIcon from './ZhIcon.vue'

import type { NavPage } from '../types'

const props=defineProps<{page:NavPage,collapsed:boolean,dark:boolean}>()
const emit=defineEmits<{toggle:[],menu:[],search:[],theme:[],create:[type:'knowledge'|'reviews'|'focus']}>()
const createMenuOpen = ref(false)
const createWrap = ref<HTMLElement | null>(null)

const pageMetaMap: Record<NavPage, { group: string; title: string }> = {
  home: { group: '知己空间', title: '总览首页' },
  knowledge: { group: '知识管理', title: '我的知识库' },
  'note-detail': { group: '知识管理', title: '知识阅读与专注编辑' },
  bookmarks: { group: '知识管理', title: '网站与工具' },
  attachments: { group: '知识管理', title: '附件管理' },
  reviews: { group: '个人成长', title: '个人复盘' },
  detail: { group: '个人复盘', title: '复盘详情' },
  focus: { group: '个人成长', title: '待办与专注' },
  analytics: { group: '个人成长', title: '成长数据' },
  trash: { group: '系统', title: '回收站' },
  settings: { group: '系统', title: '设置中心' },
  account: { group: '账号与同步', title: '个人账号' }
}

const currentMeta = computed(() => pageMetaMap[props.page])

function onDocClick(e: MouseEvent) {
  if (createWrap.value && !createWrap.value.contains(e.target as Node)) {
    createMenuOpen.value = false
  }
}

onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

function create(type:'knowledge'|'reviews'|'focus') {
  createMenuOpen.value=false
  emit('create',type)
}
</script>

<template>
  <header class="zh-topbar">
    <div class="topbar-left">
      <!-- 桌面端折叠侧栏按钮 -->
      <button
        type="button"
        class="zh-icon-btn desktop-collapse-btn"
        :title="collapsed ? '展开侧边栏' : '收起侧边栏'"
        :aria-label="collapsed ? '展开侧边栏' : '收起侧边栏'"
        @click="emit('toggle')"
      >
        <ZhIcon name="panel-left" :size="16" />
      </button>

      <!-- 移动端菜单按钮 -->
      <button
        type="button"
        class="zh-icon-btn mobile-menu-btn"
        aria-label="打开导航菜单"
        @click="emit('menu')"
      >
        <ZhIcon name="menu" :size="17" />
      </button>

      <!-- 面包屑 -->
      <div class="topbar-breadcrumb">
        <span class="crumb-group">{{ currentMeta.group }}</span>
        <span class="crumb-sep">/</span>
        <span class="crumb-title">{{ currentMeta.title }}</span>

      </div>
    </div>

    <div class="topbar-right">
      <!-- 跨页常驻活动计时控制条（仅在运行或暂停时显示） -->
      <button type="button" class="zh-search-trigger topbar-search" @click="emit('search')">
        <ZhIcon name="search" :size="15" />
        <span class="search-placeholder">搜索知识库…</span>
        <kbd class="zh-kbd">Ctrl K</kbd>
      </button>

      <!-- 统一全局新建入口 -->
      <div @keydown.esc="createMenuOpen = false" ref="createWrap" class="create-wrap">
        <button
          type="button"
          class="zh-btn-primary topbar-create-btn"
          aria-haspopup="menu"
          :aria-expanded="createMenuOpen"
          @click="createMenuOpen = !createMenuOpen"
        >
          <ZhIcon name="plus" :size="15" />
          <span class="create-text">新建</span>
          <ZhIcon name="chevron-down" :size="13" />
        </button>

        <div v-if="createMenuOpen" class="zh-card create-menu" role="menu">
          <button type="button" class="menu-item" role="menuitem" @click="create('reviews')">
            <span class="menu-icon green"><ZhIcon name="pen" :size="15" /></span>
            <div class="menu-copy">
              <strong>写新复盘</strong>
              <span>每日提纲与草稿保护</span>
            </div>

          </button>
          <button type="button" class="menu-item" role="menuitem" @click="create('focus')">
            <span class="menu-icon"><ZhIcon name="check-square" :size="15" /></span>
            <div class="menu-copy">
              <strong>添加待办 / 启动计时</strong>
              <span>前往待办与专注中心</span>
            </div>
          </button>
          <button type="button" class="menu-item" role="menuitem" @click="create('knowledge')">
            <span class="menu-icon green"><ZhIcon name="library" :size="15" /></span>
            <div class="menu-copy">
              <strong>新建知识笔记</strong>
              <span>支持收集箱、双向关联与专注写作</span>
            </div>
          </button>
        </div>
      </div>

      <!-- 统一主题切换入口 -->
      <button
        type="button"
        class="zh-icon-btn"
        :title="!dark ? '切换至深色模式' : '切换至浅色模式'"
        :aria-label="!dark ? '切换至深色模式' : '切换至浅色模式'"
        @click="emit('theme')"
      >
        <ZhIcon :name="!dark ? 'moon' : 'sun'" :size="16" />
      </button>
    </div>
  </header>
</template>

<style scoped>
.zh-topbar {
  position: sticky;
  top: 0;
  z-index: var(--zh-z-topbar);
  height: var(--zh-topbar-height);
  padding: 0 clamp(16px, 2.8vw, 36px);
  background: var(--zh-topbar-bg);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--zh-divider);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.mobile-menu-btn {
  display: none;
}

.topbar-breadcrumb {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13.5px;
  min-width: 0;
}

.crumb-group {
  color: var(--zh-muted);
  white-space: nowrap;
}

.crumb-sep {
  color: var(--zh-subtle);
}

.crumb-title {
  font-weight: 650;
  color: var(--zh-ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.demo-badge {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--zh-warning-soft);
  color: var(--zh-warning);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

/* 活动计时控制条 */
.live-timer-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 6px 0 11px;
  border-radius: 999px;
  background: var(--zh-accent-soft);
  border: 1px solid var(--zh-accent-ring);
}

.timer-jump {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: none;
  background: transparent;
  padding: 0;
  color: var(--zh-accent-deep);
  font-size: 12.5px;
  font-weight: 600;
}

.timer-pulse {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--zh-accent);
  box-shadow: 0 0 0 3px rgba(82, 163, 102, 0.25);
}

.timer-pulse.paused {
  background: var(--zh-warning);
  box-shadow: none;
}

.timer-task-short {
  max-width: 110px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  color: var(--zh-ink-secondary);
}

.timer-mini-btn {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: none;
  background: var(--zh-panel);
  color: var(--zh-accent-deep);
  display: grid;
  place-items: center;
}

.timer-mini-btn.stop {
  color: var(--zh-danger);
}

/* 新建菜单 */
.create-wrap {
  position: relative;
}

.create-menu {
  position: absolute;
  right: 0;
  top: calc(100% + 8px);
  width: 272px;
  padding: 6px;
  z-index: var(--zh-z-popover);
  box-shadow: var(--zh-overlay-shadow);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.menu-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: none;
  border-radius: 11px;
  background: transparent;
  text-align: left;
  transition: background-color 130ms ease;
}

.menu-item:hover {
  background: var(--zh-hover);
}

.menu-item.muted {
  opacity: 0.72;
}

.menu-icon {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: var(--zh-field);
  color: var(--zh-ink-secondary);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.menu-icon.green {
  background: var(--zh-accent-soft);
  color: var(--zh-accent);
}

.menu-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.menu-copy strong {
  font-size: 13px;
  color: var(--zh-ink);
}

.menu-copy span {
  font-size: 11.5px;
  color: var(--zh-muted);
}

@media (max-width: 960px) {
  .desktop-collapse-btn {
    display: none;
  }
  .mobile-menu-btn {
    display: inline-flex;
  }
  .timer-task-short {
    display: none;
  }
}

@media (max-width: 720px) {
  .crumb-group,
  .crumb-sep,
  .demo-badge {
    display: none;
  }
  .topbar-search {
    min-width: 36px;
    width: 36px;
    padding: 0;
    justify-content: center;
  }
  .search-placeholder,
  .topbar-search .zh-kbd {
    display: none;
  }
  .create-text {
    display: none;
  }
  .topbar-create-btn {
    padding: 0 11px;
  }
}
</style>
