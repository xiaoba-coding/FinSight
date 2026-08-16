const local: App.I18n.Schema = {
  system: {
    title: 'FinSight',
    // 品牌副标题（侧栏 Logo 下方）
    desc: '上市公司财报智能分析',
    updateTitle: '系统版本更新通知',
    updateContent: '检测到系统有新版本发布，是否立即刷新页面？',
    updateConfirm: '立即刷新',
    updateCancel: '稍后再说'
  },
  common: {
    action: '操作',
    add: '新增',
    addSuccess: '添加成功',
    backToHome: '返回首页',
    batchDelete: '批量删除',
    cancel: '取消',
    close: '关闭',
    check: '勾选',
    expandColumn: '展开列',
    columnSetting: '列设置',
    config: '配置',
    confirm: '确认',
    delete: '删除',
    deleteSuccess: '删除成功',
    confirmDelete: '确认删除吗？',
    edit: '编辑',
    warning: '警告',
    error: '错误',
    index: '序号',
    keywordSearch: '请输入关键词搜索',
    logout: '退出登录',
    logoutConfirm: '确认退出登录吗？',
    navigation: '主导航',
    userInfo: '用户信息',
    settings: '设置',
    lookForward: '敬请期待',
    modify: '修改',
    modifySuccess: '修改成功',
    noData: '无数据',
    operate: '操作',
    pleaseCheckValue: '请检查输入的值是否合法',
    refresh: '刷新',
    reset: '重置',
    search: '搜索',
    switch: '切换',
    tip: '提示',
    trigger: '触发',
    update: '更新',
    updateSuccess: '更新成功',
    userCenter: '个人中心',
    yesOrNo: {
      yes: '是',
      no: '否'
    }
  },
  request: {
    logout: '请求失败后登出用户',
    logoutMsg: '用户状态失效，请重新登录',
    logoutWithModal: '请求失败后弹出模态框再登出用户',
    logoutWithModalMsg: '用户状态失效，请重新登录',
    refreshToken: '请求的token已过期，刷新token',
    tokenExpired: 'token已过期'
  },
  theme: {
    themeSchema: {
      title: '主题模式',
      light: '亮色模式',
      dark: '暗黑模式',
      auto: '跟随系统'
    },
    grayscale: '灰色模式',
    colourWeakness: '色弱模式',
    layoutMode: {
      title: '布局模式',
      vertical: '左侧菜单模式',
      'vertical-mix': '左侧菜单混合模式',
      horizontal: '顶部菜单模式',
      'horizontal-mix': '顶部菜单混合模式',
      reverseHorizontalMix: '一级菜单与子级菜单位置反转'
    },
    recommendColor: '应用推荐算法的颜色',
    recommendColorDesc: '推荐颜色的算法参照',
    themeColor: {
      title: '主题颜色',
      primary: '主色',
      info: '信息色',
      success: '成功色',
      warning: '警告色',
      error: '错误色',
      followPrimary: '跟随主色'
    },
    scrollMode: {
      title: '滚动模式',
      wrapper: '外层滚动',
      content: '主体滚动'
    },
    page: {
      animate: '页面切换动画',
      mode: {
        title: '页面切换动画类型',
        'fade-slide': '滑动',
        fade: '淡入淡出',
        'fade-bottom': '底部消退',
        'fade-scale': '缩放消退',
        'zoom-fade': '渐变',
        'zoom-out': '闪现',
        none: '无'
      }
    },
    fixedHeaderAndTab: '固定头部和标签栏',
    header: {
      height: '头部高度',
      breadcrumb: {
        visible: '显示面包屑',
        showIcon: '显示面包屑图标'
      },
      multilingual: {
        visible: '显示多语言按钮'
      }
    },
    tab: {
      visible: '显示标签栏',
      cache: '标签栏信息缓存',
      height: '标签栏高度',
      mode: {
        title: '标签栏风格',
        chrome: '谷歌风格',
        button: '按钮风格'
      }
    },
    sider: {
      inverted: '深色侧边栏',
      width: '侧边栏宽度',
      collapsedWidth: '侧边栏折叠宽度',
      mixWidth: '混合布局侧边栏宽度',
      mixCollapsedWidth: '混合布局侧边栏折叠宽度',
      mixChildMenuWidth: '混合布局子菜单宽度'
    },
    footer: {
      visible: '显示底部',
      fixed: '固定底部',
      height: '底部高度',
      right: '底部局右'
    },
    watermark: {
      visible: '显示全屏水印',
      text: '水印文本'
    },
    themeDrawerTitle: '主题配置',
    pageFunTitle: '页面功能',
    resetCacheStrategy: {
      title: '重置缓存策略',
      close: '关闭页面',
      refresh: '刷新页面'
    },
    configOperation: {
      copyConfig: '复制配置',
      copySuccessMsg: '复制成功，请替换 src/theme/settings.ts 中的变量 themeSettings',
      resetConfig: '重置配置',
      resetSuccessMsg: '重置成功'
    }
  },
  route: {
    login: '登录',
    403: '无权限',
    404: '页面不存在',
    500: '服务器错误',
    'iframe-page': '外链页面',
    chat: '财报问答',
    'chat-history': '聊天记录',
    'knowledge-base': '财报库',
    'org-tag': '组织标签',
    user: '用户管理',
    'personal-center': '个人中心'
  },
  page: {
    login: {
      common: {
        loginOrRegister: '登录 / 注册',
        login: '登录账号',
        register: '注册账号',
        userNamePlaceholder: '请输入用户名',
        phonePlaceholder: '请输入手机号',
        codePlaceholder: '请输入验证码',
        passwordPlaceholder: '请输入密码',
        confirmPasswordPlaceholder: '请再次输入密码',
        codeLogin: '验证码登录',
        confirm: '确定',
        back: '返回',
        validateSuccess: '验证成功',
        loginSuccess: '登录成功',
        welcomeBack: '欢迎回来，{userName} ！',
        agree: '登录即代表已阅读并同意我们的',
        protocol: '用户协议',
        policy: '隐私政策',
        registerSuccess: '注册成功'
      },
      pwdLogin: {
        title: '密码登录',
        rememberMe: '记住我',
        forgetPassword: '忘记密码？',
        register: '注册账号',
        otherAccountLogin: '其他账号登录',
        otherLoginMode: '其他登录方式',
        superAdmin: '超级管理员',
        admin: '管理员',
        user: '普通用户'
      },
      codeLogin: {
        title: '验证码登录',
        getCode: '获取验证码',
        reGetCode: '{time}秒后重新获取',
        sendCodeSuccess: '验证码发送成功',
        imageCodePlaceholder: '请输入图片验证码'
      },
      register: {
        title: '注册账号',
        agreement: '我已经仔细阅读并接受',
        protocol: '《用户协议》',
        policy: '《隐私权政策》'
      },
      resetPwd: {
        title: '重置密码'
      },
      bindWeChat: {
        title: '绑定微信'
      }
    }
  },
  chat: {
    // 聊天消息中的助手名称（避免重复显示品牌字标）
    assistantName: '财报分析助手',
    // 聊天输入框占位文案
    placeholder: '询问财报中的指标、趋势或风险',
    // 新会话空状态
    analysisStarterTitle: '开始一项财报分析',
    analysisStarterDesc: '选择一个分析任务，或直接输入你关注的公司、报告期和财务问题',
    analysisPrompts: {
      profitability: '分析营业收入、毛利率和净利润的变化',
      cashFlow: '评价经营现金流质量及其与净利润的匹配度',
      balanceSheet: '检查资产负债表中的异常变动项目',
      statementLinkage: '检查三张财务报表的勾稽关系',
      trend: '对比近三年核心财务指标趋势',
      auditRisk: '查找审计意见、重大风险与或有事项'
    },
    // 回答结构标签
    analysisConclusion: '财报分析结论',
    analysisBasis: '基于已解析财报内容生成，请结合引用证据核验',
    calculationEvidence: '财务计算',
    citationEvidence: '引用证据',
    analysisType: '财报分析',
    // 第二阶段：财报上下文与证据工作台
    analysisScope: '当前财报范围',
    analysisMode: '分析模式',
    selectReports: '选择最多两份财报',
    noReportSelected: '尚未选择财报，回答可能检索全部知识库',
    singleReportMode: '单份解读',
    compareMode: '双报告对比',
    generateComparisonQuestion: '生成对比问题',
    comparisonPrompt:
      '分别梳理{companies}的盈利能力、现金流质量和资产负债结构，并进行横向分析；使用表格列出核心指标、差异及风险，逐项给出原文证据。',
    evidenceDrawerTitle: '财报证据详情',
    evidencePage: '第{page}页',
    relevanceScore: '相关度',
    evidenceLocation: '原文位置',
    evidenceExcerpt: '命中原文',
    noEvidenceExcerpt: '该引用暂无可展示的原文片段',
    openOriginalAtPage: '打开原文并定位此页',
    inspectEvidence: '查看第{page}页证据详情',
    // 复制成功提示
    copySuccess: '复制成功',
    // 服务器繁忙提示（消息出错时展示）
    serverBusy: '服务器繁忙，请稍后再试',
    // 连接状态标签
    wsStatus: '连接状态：',
    // 引用角标：表格类型标识
    citationTable: '表格',
    // 引用角标：文本类型标识
    citationText: '文本',
    // 计算面板标题
    calcTitle: '计算过程',
    // 计算结果标签
    calcResult: '计算结果',
    // 计算过程第 n 步（命名参数 n）
    calcStep: '第{n}步',
    // 结果整体单位标签
    calcResultUnit: '整体单位',
    // 打开原文操作
    openOriginal: '打开原文',
    // 用户筛选标签（历史记录页）
    userLabel: '用户',
    // 时间筛选标签（历史记录页）
    timeLabel: '时间',
    // 下载链接获取中提示（命名参数 name）
    downloadLoading: '正在获取文件下载链接: {name}',
    // 下载链接打开成功提示（命名参数 name）
    downloadSuccess: '文件下载链接已打开: {name}',
    // 下载失败提示（命名参数 name）
    downloadFailed: '文件下载失败: {name}',
    // 未获取到下载链接提示
    noDownloadUrl: '未能获取到下载链接',
    // 未知错误兜底文案
    unknownError: '未知错误',
    // 会话列表标题
    conversationTitle: '会话',
    // 新建会话按钮
    newConversation: '新建财报分析',
    // 当前空会话未产生实际对话时的提示
    emptyConversationExists: '请先在当前会话中发送消息，再新建会话',
    // 空会话标题
    newConversationTitle: '新财报分析',
    // 删除会话操作
    deleteConversation: '删除会话',
    // 删除会话确认文案
    deleteConversationConfirm: '确认删除该会话吗？',
    // 引用文档无原文可查看提示（如评测数据无 file_upload 记录）
    noOriginal: '该文档暂无原文可查看',
    // 输入框快捷键提示：Enter 发送
    enterToSend: 'Enter 发送',
    // 输入框快捷键提示：Shift+Enter 换行
    shiftEnterNewline: 'Shift + Enter 换行',
    // 历史会话分组标题
    recentConversations: '最近分析'
  },
  kb: {
    // 解析状态列标题
    parseStatusTitle: '解析状态',
    // 解析状态
    parseStatus: {
      // 待解析
      pending: '待解析',
      // 解析中
      parsing: '解析中',
      // 解析成功
      success: '解析成功',
      // 解析失败
      failed: '解析失败'
    },
    // 分块数列标题
    chunkCount: '解析覆盖',
    // 表格分块数（分块构成 tooltip）
    tableChunks: '表格块',
    // 总页数（分块构成 tooltip）
    totalPages: '总页数',
    // 解析错误信息标签
    parseError: '解析错误',
    // 文件列表卡片标题
    fileListTitle: '财报库',
    // 文件名列
    fileName: '财报文件',
    // 财报文件元信息
    financialReport: '财报文档',
    securityCode: '证券代码',
    analysisReady: '可分析',
    // 文件大小列
    fileSize: '文件大小',
    // 上传状态列
    uploadStatus: '上传状态',
    // 组织标签列
    orgTag: '组织标签',
    // 是否公开列
    isPublic: '是否公开',
    // 公开标记
    public: '公开',
    // 私有标记
    private: '私有',
    // 上传时间列
    uploadTime: '上传时间',
    // 预览操作
    preview: '预览',
    // 删除确认文案
    deleteConfirm: '确认删除当前文件吗？',
    // 检索知识库按钮
    searchKnowledgeBase: '检索财报',
    // 续传操作
    resumeUpload: '续传',
    // 上传中断标记
    uploadInterrupted: '上传中断',
    // 上传完成标记
    completed: '已完成',
    // 文件预览弹窗标题
    filePreview: '文件预览',
    // 续传时文件不一致提示
    fileMismatch: '两次上传的文件不一致',
    // 检索弹窗标题
    searchTitle: '财报检索',
    // topK 参数
    topK: 'topK',
    // 关键字参数
    keyword: '关键字',
    // topK 输入占位
    topKPlaceholder: '请输入topK',
    // 关键字输入占位
    keywordPlaceholder: '请输入关键字',
    // 来源标记
    source: '来源',
    // 上传弹窗标题
    uploadTitle: '文件上传',
    // 标签描述字段
    fileDesc: '标签描述',
    // 上传文件按钮
    uploadFile: '上传文件',
    // 保存按钮
    save: '保存',
    // 索引选择（检索参数）
    index: '索引',
    // 启用精排开关
    rerank: '精排',
    // 生产索引选项
    indexDefault: '生产索引（knowledge_base）',
    // Qwen3 索引选项
    indexQwen3: 'Qwen3 索引（knowledge_base_qwen3）',
    // 下载按钮
    download: '下载',
    // 预览失败提示
    previewFailed: '预览失败',
    // 下载失败提示
    downloadFailed: '下载失败',
    // 开始下载提示
    downloadStarted: '开始下载文件',
    // 网络错误提示
    networkError: '网络错误',
    // 文件指纹校验中（MD5 计算阶段）
    hashing: '校验中',
    // 上传提交失败提示（校验失败/入队异常）
    uploadSubmitFailed: '上传提交失败，请检查文件与组织标签后重试'
  },
  admin: {
    // 用户列表卡片标题
    userList: '用户列表',
    // 标签列
    tag: '标签',
    // 邮箱列
    email: '邮箱',
    // 启用状态列
    enabledStatus: '是否启用',
    // 已启用
    enabled: '已启用',
    // 已禁用
    disabled: '已禁用',
    // 创建时间列
    createTime: '创建时间',
    // 最后登录时间列
    lastLoginTime: '最后登录时间',
    // 分配组织标签操作
    assignOrgTags: '分配组织标签',
    // 搜索关键词
    keyword: '关键词',
    // 搜索关键词占位
    keywordPlaceholder: '请输入关键词',
    // 组织标签（管理页筛选/表单）
    orgTag: '组织标签',
    // 启用状态占位
    enabledStatusPlaceholder: '请选择启用状态',
    // 组织标签页卡片标题
    orgTagTitle: '组织标签',
    // 标签名称
    tagName: '标签名称',
    // 描述
    description: '描述',
    // 新增下级
    addChild: '新增下级',
    // 删除标签确认
    deleteTagConfirm: '确认删除当前标签吗？',
    // 标签Id前缀校验错误
    tagIdPrivatePrefixError: '标签Id不能以PRIVATE_开头',
    // 操作成功
    operateSuccess: '操作成功',
    // 标签Id
    tagId: '标签Id',
    // 标签Id占位
    tagIdPlaceholder: '请输入标签Id',
    // 标签名称占位
    tagNamePlaceholder: '请输入标签名称',
    // 所属标签
    parentTag: '所属标签',
    // 标签描述
    tagDescription: '标签描述',
    // 标签描述占位
    tagDescriptionPlaceholder: '请输入标签描述',
    // 组织标签设置弹窗标题
    orgTagSettingTitle: '组织标签设置',
    // 用户名（只读）
    username: '用户名',
    // 主标签标记
    primaryTag: '主标签',
    // 设置主标签弹窗标题
    setPrimaryTagTitle: '设置主标签',
    // 设置主标签确认文案
    setPrimaryTagConfirm: '确定将当前标签设置为主标签吗？'
  },
  form: {
    required: '不能为空',
    userName: {
      required: '请输入用户名',
      invalid: '用户名格式不正确'
    },
    phone: {
      required: '请输入手机号',
      invalid: '手机号格式不正确'
    },
    pwd: {
      required: '请输入密码',
      invalid: '密码格式不正确，6-18位字符，包含字母、数字、下划线'
    },
    confirmPwd: {
      required: '请输入确认密码',
      invalid: '两次输入密码不一致'
    },
    code: {
      required: '请输入验证码',
      invalid: '验证码格式不正确'
    },
    email: {
      required: '请输入邮箱',
      invalid: '邮箱格式不正确'
    }
  },
  dropdown: {
    closeCurrent: '关闭',
    closeOther: '关闭其它',
    closeLeft: '关闭左侧',
    closeRight: '关闭右侧',
    closeAll: '关闭所有'
  },
  icon: {
    themeConfig: '主题配置',
    themeSchema: '主题模式',
    lang: '切换语言',
    fullscreen: '全屏',
    fullscreenExit: '退出全屏',
    reload: '刷新页面',
    collapse: '折叠菜单',
    expand: '展开菜单',
    pin: '固定',
    unpin: '取消固定'
  },
  datatable: {
    itemCount: '共 {total} 条'
  }
};

export default local;
