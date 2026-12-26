export type NavPage =
  | 'home'        // 总览首页
  | 'knowledge'   // 知识管理 · 我的知识库 (UI-04)
  | 'note-detail' // 知识管理 · 独立知识阅读与专注写作页 (UI-04)
  | 'bookmarks'   // 知识管理 · 网站与工具 (UI-04)
  | 'attachments' // 知识管理 · 附件管理 (UI-04)
  | 'reviews'     // 个人成长 · 个人复盘
  | 'detail'      // 复盘阅读详情页
  | 'focus'       // 个人成长 · 待办与专注
  | 'analytics'   // 个人成长 · 成长数据
  | 'trash'       // 底部固定 · 回收站 (UI-04)
  | 'settings'    // 底部固定 · 设置中心
  | 'account'     // 底部固定 · 个人账号 (UI-04)
