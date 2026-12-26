<script setup lang="ts">
import { computed } from 'vue'
import ZhIcon, { type ZhIconName } from './ZhIcon.vue'

import type { NavPage } from '../types'

const props = defineProps<{page:NavPage, collapsed:boolean, name:string, status:string}>()
const mobile = defineModel<boolean>('mobile')
const emit = defineEmits<{navigate:[id:NavPage]}>()

interface NavItemDef {
  id: NavPage
  label: string
  icon: ZhIconName
  badge?: () => number
  badgePrimary?: boolean
  inDev?: boolean
}

const knowledgeItems: NavItemDef[] = [
  { id: 'knowledge', label: '我的知识库', icon: 'library' },
  { id: 'bookmarks', label: '网站与工具', icon: 'globe' },
  { id: 'attachments', label: '附件管理', icon: 'paperclip' }
]

const growthItems: NavItemDef[] = [
  { id: 'reviews', label: '个人复盘', icon: 'calendar' },
  { id: 'focus', label: '待办与专注', icon: 'check-square' },
  { id: 'analytics', label: '成长数据', icon: 'chart' }
]

const bottomItems: NavItemDef[] = [
  { id: 'trash', label: '回收站', icon: 'trash' },
  { id: 'settings', label: '设置中心', icon: 'settings' }
]

const userInitial = computed(()=>props.name.slice(0,1) || '知')
function isPageActive(id: NavPage) { return props.page === id }
function handleNav(id: NavPage) {
  mobile.value = false
  emit('navigate',id)
}
</script>

<template>
  <!-- 移动端抽屉遮罩 -->
  <div
    v-if="mobile"
    class="sidebar-backdrop"
    @click="mobile = false"
  />

  <!-- 桌面侧栏 + 移动端完整抽屉 -->
  <aside
    class="zh-sidebar"
    :class="{ collapsed, open: mobile }"
    aria-label="主导航栏"
  >
    <!-- 品牌区 -->
    <div class="sidebar-brand" @click="handleNav('home')">
      <div class="brand-mark" title="知己 ZHIJI">
        <ZhIcon name="leaf" :size="18" />
      </div>
      <div v-show="!collapsed" class="brand-text">
        <div class="brand-title-row">
          <span class="brand-title">知己</span>
          <span class="brand-en">ZHIJI</span>
        </div>
        <span class="brand-sub">个人知识与成长空间</span>
      </div>
      <button
        type="button"
        class="mobile-close"
        aria-label="关闭导航"
        @click.stop="mobile = false"
      >
        <ZhIcon name="close" :size="18" />
      </button>
    </div>

    <!-- 滚动导航主体 -->
    <nav class="sidebar-scroll" aria-label="功能导航">
      <!-- 顶层：总览首页 -->
      <div class="nav-group">
        <button
          type="button"
          class="nav-item"
          :class="{ active: isPageActive('home') }"
          :data-tooltip="collapsed ? '总览首页' : undefined"
          :title="collapsed ? '总览首页' : undefined"
          :aria-current="isPageActive('home') ? 'page' : undefined"
          @click="handleNav('home')"
        >
          <span class="nav-icon"><ZhIcon name="home" :size="17" /></span>
          <span v-show="!collapsed" class="nav-label">总览首页</span>
        </button>
      </div>

      <div class="nav-divider" />

      <!-- 分组 1：知识管理 -->
      <div class="nav-group">
        <div v-show="!collapsed" class="nav-group-label">知识管理</div>
        <button
          v-for="item in knowledgeItems"
          :key="item.id"
          type="button"
          class="nav-item"
          :class="{ active: isPageActive(item.id) }"
          :data-tooltip="collapsed ? item.label : undefined"
          :title="collapsed ? item.label : undefined"
          :aria-current="isPageActive(item.id) ? 'page' : undefined"
          @click="handleNav(item.id)"
        >
          <span class="nav-icon"><ZhIcon :name="item.icon" :size="17" /></span>
          <span v-show="!collapsed" class="nav-label">{{ item.label }}</span>
        </button>
      </div>

      <div class="nav-divider" />

      <!-- 分组 2：个人成长 -->
      <div class="nav-group">
        <div v-show="!collapsed" class="nav-group-label">个人成长</div>
        <button
          v-for="item in growthItems"
          :key="item.id"
          type="button"
          class="nav-item"
          :class="{ active: isPageActive(item.id) }"
          :data-tooltip="collapsed ? item.label : undefined"
          :title="collapsed ? item.label : undefined"
          :aria-current="isPageActive(item.id) ? 'page' : undefined"
          @click="handleNav(item.id)"
        >
          <span class="nav-icon"><ZhIcon :name="item.icon" :size="17" /></span>
          <span v-show="!collapsed" class="nav-label">{{ item.label }}</span>
        </button>
      </div>
    </nav>

    <!-- 底部固定区域：回收站 / 设置中心 / 个人账号 -->
    <div class="sidebar-footer">
      <div class="nav-group footer-links">
        <button
          v-for="item in bottomItems"
          :key="item.id"
          type="button"
          class="nav-item compact"
          :class="{ active: isPageActive(item.id) }"
          :data-tooltip="collapsed ? item.label : undefined"
          :title="collapsed ? item.label : undefined"
          :aria-current="isPageActive(item.id) ? 'page' : undefined"
          @click="handleNav(item.id)"
        >
          <span class="nav-icon"><ZhIcon :name="item.icon" :size="16" /></span>
          <span v-show="!collapsed" class="nav-label">{{ item.label }}</span>
        </button>
      </div>

      <!-- 底部悬浮个人账号卡片（承接图 1 质感） -->
      <button
        type="button"
        class="profile-card" aria-label="个人账号与同步"
        :class="{ active: isPageActive('account'), compact: collapsed }"
        :data-tooltip="collapsed ? `个人账号 · ${name}` : undefined"
        :title="collapsed ? `个人账号 · ${name}` : undefined"
        @click="handleNav('account')"
      >
        <div class="profile-avatar">
          <span>{{ userInitial }}</span>
          <i v-if="status === '已同步'" class="status-dot" :title="status" />
        </div>
        <div v-show="!collapsed" class="profile-meta">
          <div class="profile-name">{{ name }}</div>
          <div class="profile-sub">{{ status }}</div>
        </div>
        <span v-show="!collapsed" class="profile-chevron">
          <ZhIcon name="chevron-right" :size="14" />
        </span>
      </button>
    </div>
  </aside>

  <!-- 移动端独立底部触控导航栏（<= 768px 显示） -->
  <nav class="mobile-bottom-nav" aria-label="移动端快捷导航">
    <button
      type="button"
      class="mobile-tab"
      :class="{ active: isPageActive('home') }"
      @click="handleNav('home')"
    >
      <ZhIcon name="home" :size="19" />
      <span>首页</span>
    </button>
    <button
      type="button"
      class="mobile-tab"
      :class="{ active: isPageActive('knowledge') }"
      @click="handleNav('knowledge')"
    >
      <ZhIcon name="library" :size="19" />
      <span>知识库</span>
    </button>
    <button
      type="button"
      class="mobile-tab"
      :class="{ active: isPageActive('reviews') }"
      @click="handleNav('reviews')"
    >
      <ZhIcon name="calendar" :size="19" />
      <span>复盘</span>
    </button>
    <button
      type="button"
      class="mobile-tab"
      :class="{ active: isPageActive('focus') }"
      @click="handleNav('focus')"
    >
      <ZhIcon name="check-square" :size="19" />
      <span>专注</span>
    </button>
    <button
      type="button"
      class="mobile-tab"
      :class="{ active: mobile }"
      @click="mobile = true"
    >
      <ZhIcon name="more" :size="19" />
      <span>更多</span>
    </button>
  </nav>
</template>

<style scoped>
.zh-sidebar {
  position: sticky;
  top: 0;
  height: 100vh;
  width: var(--zh-nav-width);
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  padding: 18px 12px 14px;
  background: var(--zh-sidebar-grad);
  border-right: 1px solid var(--zh-divider);
  user-select: none;
  z-index: var(--zh-z-sidebar);
  transition: width 200ms ease, transform 220ms ease, padding 200ms ease;
}

.zh-sidebar.collapsed {
  width: var(--zh-nav-collapsed);
  padding: 18px 10px 14px;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 16px;
  cursor: pointer;
}

.zh-sidebar.collapsed .sidebar-brand {
  justify-content: center;
  padding: 4px 0 16px;
}

.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--zh-accent);
  color: var(--zh-on-accent);
  display: grid;
  place-items: center;
  box-shadow: var(--zh-accent-glow);
  flex-shrink: 0;
}

.brand-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.brand-title-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.brand-title {
  font-size: 16.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--zh-ink);
  line-height: 1.2;
}

.brand-en {
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--zh-accent-deep);
}

.brand-sub {
  font-size: 11px;
  color: var(--zh-muted);
  margin-top: 2px;
  white-space: nowrap;
}

.mobile-close {
  display: none;
  margin-left: auto;
  border: none;
  background: transparent;
  color: var(--zh-muted);
  padding: 4px;
  border-radius: 8px;
}

.sidebar-scroll {
  flex: 1;
  overflow-y: auto;
  overflow-x: visible;
  padding: 2px 0 10px;
}

.zh-sidebar.collapsed .sidebar-scroll {
  overflow: visible;
}

.nav-group {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.nav-group-label {
  padding: 6px 11px 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--zh-muted);
  letter-spacing: 0.04em;
}

.nav-divider {
  height: 1px;
  margin: 10px 8px;
  background: var(--zh-divider);
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  height: 38px;
  padding: 0 11px;
  border: 1px solid transparent;
  border-radius: 11px;
  background: transparent;
  color: var(--zh-ink-secondary);
  font-size: 13.5px;
  font-weight: 500;
  text-align: left;
  transition: background-color 140ms ease, color 140ms ease, box-shadow 140ms ease, border-color 140ms ease;
}

.nav-item.compact {
  height: 35px;
  font-size: 13px;
}

.zh-sidebar.collapsed .nav-item {
  justify-content: center;
  padding: 0;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.58);
  color: var(--zh-ink);
}

[data-theme="dark"] .nav-item:hover {
  background: rgba(255, 255, 255, 0.055);
}

.nav-item.active {
  background: var(--zh-panel);
  color: var(--zh-ink);
  font-weight: 600;
  border-color: var(--zh-border);
  box-shadow: var(--zh-shadow-pill);
}

.nav-icon {
  display: inline-flex;
  color: var(--zh-muted);
  transition: color 140ms ease;
  flex-shrink: 0;
}

.nav-item.active .nav-icon {
  color: var(--zh-accent);
}

.nav-label {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-badge {
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--zh-field);
  color: var(--zh-muted);
}

.nav-badge.primary {
  background: var(--zh-accent);
  color: var(--zh-on-accent);
}

.nav-stage-dot {
  font-size: 10px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--zh-field);
  color: var(--zh-subtle);
}

.collapsed-dot {
  position: absolute;
  top: 7px;
  right: 11px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--zh-accent);
}

/* 收起后的悬浮提示 Tooltip */
.zh-sidebar.collapsed [data-tooltip]:hover::after {
  content: attr(data-tooltip);
  position: absolute;
  left: calc(100% + 12px);
  top: 50%;
  transform: translateY(-50%);
  padding: 6px 10px;
  border-radius: 9px;
  background: var(--zh-panel-elevated);
  color: var(--zh-ink);
  border: 1px solid var(--zh-border-strong);
  box-shadow: var(--zh-shadow-pill);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  z-index: 80;
  pointer-events: none;
}

/* 底部固定区域 */
.sidebar-footer {
  padding-top: 10px;
  border-top: 1px solid var(--zh-divider);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.profile-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border-radius: 14px;
  background: var(--zh-panel);
  border: 1px solid var(--zh-border);
  box-shadow: var(--zh-shadow-pill);
  text-align: left;
  transition: border-color 140ms ease, box-shadow 140ms ease;
}

.profile-card:hover,
.profile-card.active {
  border-color: var(--zh-accent-ring);
  box-shadow: 0 6px 18px -6px rgba(82, 163, 102, 0.25);
}

.profile-card.compact {
  justify-content: center;
  padding: 8px;
}

.profile-avatar {
  position: relative;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--zh-accent);
  color: var(--zh-on-accent);
  display: grid;
  place-items: center;
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}

.status-dot {
  position: absolute;
  right: -1px;
  bottom: -1px;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #3bc46d;
  border: 2px solid var(--zh-panel);
}

.profile-meta {
  flex: 1;
  min-width: 0;
}

.profile-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--zh-ink);
  line-height: 1.25;
}

.profile-sub {
  font-size: 11px;
  color: var(--zh-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 1px;
}

.profile-chevron {
  color: var(--zh-subtle);
  display: inline-flex;
}

.sidebar-backdrop {
  display: none;
}

.mobile-bottom-nav {
  display: none;
}

@media (max-width: 960px) {
  .zh-sidebar,
  .zh-sidebar.collapsed {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    width: 264px;
    padding: 18px 14px 16px;
    transform: translateX(-105%);
    box-shadow: var(--zh-overlay-shadow);
  }
  .zh-sidebar.open {
    transform: translateX(0);
  }
  .mobile-close {
    display: inline-flex;
  }
  .sidebar-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    background: rgba(15, 24, 18, 0.4);
    backdrop-filter: blur(2px);
    z-index: 25;
  }
}

@media (max-width: 768px) {
  .mobile-bottom-nav {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    height: calc(var(--zh-mobile-bar-height) + env(safe-area-inset-bottom, 0px));
    padding: 6px 8px env(safe-area-inset-bottom, 0px);
    background: var(--zh-panel);
    border-top: 1px solid var(--zh-border);
    box-shadow: 0 -6px 24px -10px rgba(20, 42, 28, 0.14);
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    align-items: center;
    z-index: 22;
  }

  .mobile-tab {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    height: 48px;
    border: none;
    border-radius: 12px;
    background: transparent;
    color: var(--zh-muted);
    font-size: 11px;
    font-weight: 500;
  }

  .mobile-tab.active {
    color: var(--zh-accent);
    background: var(--zh-accent-soft);
    font-weight: 600;
  }
}
</style>
