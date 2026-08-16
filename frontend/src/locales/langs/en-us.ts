const local: App.I18n.Schema = {
  system: {
    title: 'FinSight',
    // Brand subtitle (below logo in sidebar)
    desc: 'Listed Company Report Intelligence',
    updateTitle: 'System Version Update Notification',
    updateContent: 'A new version of the system has been detected. Do you want to refresh the page immediately?',
    updateConfirm: 'Refresh immediately',
    updateCancel: 'Later'
  },
  common: {
    action: 'Action',
    add: 'Add',
    addSuccess: 'Add Success',
    backToHome: 'Back to home',
    batchDelete: 'Batch Delete',
    cancel: 'Cancel',
    close: 'Close',
    check: 'Check',
    expandColumn: 'Expand Column',
    columnSetting: 'Column Setting',
    config: 'Config',
    confirm: 'Confirm',
    delete: 'Delete',
    deleteSuccess: 'Delete Success',
    confirmDelete: 'Are you sure you want to delete?',
    edit: 'Edit',
    warning: 'Warning',
    error: 'Error',
    index: 'Index',
    keywordSearch: 'Please enter keyword',
    logout: 'Logout',
    logoutConfirm: 'Are you sure you want to log out?',
    navigation: 'Main navigation',
    userInfo: 'User information',
    settings: 'Settings',
    lookForward: 'Coming soon',
    modify: 'Modify',
    modifySuccess: 'Modify Success',
    noData: 'No Data',
    operate: 'Operate',
    pleaseCheckValue: 'Please check whether the value is valid',
    refresh: 'Refresh',
    reset: 'Reset',
    search: 'Search',
    switch: 'Switch',
    tip: 'Tip',
    trigger: 'Trigger',
    update: 'Update',
    updateSuccess: 'Update Success',
    userCenter: 'User Center',
    yesOrNo: {
      yes: 'Yes',
      no: 'No'
    }
  },
  request: {
    logout: 'Logout user after request failed',
    logoutMsg: 'User status is invalid, please log in again',
    logoutWithModal: 'Pop up modal after request failed and then log out user',
    logoutWithModalMsg: 'User status is invalid, please log in again',
    refreshToken: 'The requested token has expired, refresh the token',
    tokenExpired: 'The requested token has expired'
  },
  theme: {
    themeSchema: {
      title: 'Theme Schema',
      light: 'Light',
      dark: 'Dark',
      auto: 'Follow System'
    },
    grayscale: 'Grayscale',
    colourWeakness: 'Colour Weakness',
    layoutMode: {
      title: 'Layout Mode',
      vertical: 'Vertical Menu Mode',
      horizontal: 'Horizontal Menu Mode',
      'vertical-mix': 'Vertical Mix Menu Mode',
      'horizontal-mix': 'Horizontal Mix menu Mode',
      reverseHorizontalMix: 'Reverse first level menus and child level menus position'
    },
    recommendColor: 'Apply Recommended Color Algorithm',
    recommendColorDesc: 'The recommended color algorithm refers to',
    themeColor: {
      title: 'Theme Color',
      primary: 'Primary',
      info: 'Info',
      success: 'Success',
      warning: 'Warning',
      error: 'Error',
      followPrimary: 'Follow Primary'
    },
    scrollMode: {
      title: 'Scroll Mode',
      wrapper: 'Wrapper',
      content: 'Content'
    },
    page: {
      animate: 'Page Animate',
      mode: {
        title: 'Page Animate Mode',
        fade: 'Fade',
        'fade-slide': 'Slide',
        'fade-bottom': 'Fade Zoom',
        'fade-scale': 'Fade Scale',
        'zoom-fade': 'Zoom Fade',
        'zoom-out': 'Zoom Out',
        none: 'None'
      }
    },
    fixedHeaderAndTab: 'Fixed Header And Tab',
    header: {
      height: 'Header Height',
      breadcrumb: {
        visible: 'Breadcrumb Visible',
        showIcon: 'Breadcrumb Icon Visible'
      },
      multilingual: {
        visible: 'Display multilingual button'
      }
    },
    tab: {
      visible: 'Tab Visible',
      cache: 'Tag Bar Info Cache',
      height: 'Tab Height',
      mode: {
        title: 'Tab Mode',
        chrome: 'Chrome',
        button: 'Button'
      }
    },
    sider: {
      inverted: 'Dark Sider',
      width: 'Sider Width',
      collapsedWidth: 'Sider Collapsed Width',
      mixWidth: 'Mix Sider Width',
      mixCollapsedWidth: 'Mix Sider Collapse Width',
      mixChildMenuWidth: 'Mix Child Menu Width'
    },
    footer: {
      visible: 'Footer Visible',
      fixed: 'Fixed Footer',
      height: 'Footer Height',
      right: 'Right Footer'
    },
    watermark: {
      visible: 'Watermark Full Screen Visible',
      text: 'Watermark Text'
    },
    themeDrawerTitle: 'Theme Configuration',
    pageFunTitle: 'Page Function',
    resetCacheStrategy: {
      title: 'Reset Cache Strategy',
      close: 'Close Page',
      refresh: 'Refresh Page'
    },
    configOperation: {
      copyConfig: 'Copy Config',
      copySuccessMsg: 'Copy Success, Please replace the variable "themeSettings" in "src/theme/settings.ts"',
      resetConfig: 'Reset Config',
      resetSuccessMsg: 'Reset Success'
    }
  },
  route: {
    login: 'Login',
    403: 'No Permission',
    404: 'Page Not Found',
    500: 'Server Error',
    'iframe-page': 'Iframe',
    chat: 'Report Q&A',
    'chat-history': 'Chat History',
    'knowledge-base': 'Report Library',
    'org-tag': 'Organization Tag',
    user: 'User Management',
    'personal-center': 'Personal Center'
  },
  page: {
    login: {
      common: {
        loginOrRegister: 'Login / Register',
        login: 'Sign in',
        register: 'Sign up',
        userNamePlaceholder: 'Please enter user name',
        phonePlaceholder: 'Please enter phone number',
        codePlaceholder: 'Please enter verification code',
        passwordPlaceholder: 'Please enter password',
        confirmPasswordPlaceholder: 'Please enter password again',
        codeLogin: 'Verification code login',
        confirm: 'Confirm',
        back: 'Back',
        validateSuccess: 'Verification passed',
        loginSuccess: 'Login successfully',
        welcomeBack: 'Welcome back, {userName} !',
        agree: 'By logging in you agree to our',
        protocol: 'User Agreement',
        policy: 'Privacy Policy',
        registerSuccess: 'Registered successfully'
      },
      pwdLogin: {
        title: 'Password Login',
        rememberMe: 'Remember me',
        forgetPassword: 'Forget password?',
        register: 'Register',
        otherAccountLogin: 'Other Account Login',
        otherLoginMode: 'Other Login Mode',
        superAdmin: 'Super Admin',
        admin: 'Admin',
        user: 'User'
      },
      codeLogin: {
        title: 'Verification Code Login',
        getCode: 'Get verification code',
        reGetCode: 'Reacquire after {time}s',
        sendCodeSuccess: 'Verification code sent successfully',
        imageCodePlaceholder: 'Please enter image verification code'
      },
      register: {
        title: 'Register',
        agreement: 'I have read and agree to',
        protocol: '《User Agreement》',
        policy: '《Privacy Policy》'
      },
      resetPwd: {
        title: 'Reset Password'
      },
      bindWeChat: {
        title: 'Bind WeChat'
      }
    }
  },
  chat: {
    // Assistant label in messages (keeps the brand wordmark unique to the sidebar)
    assistantName: 'Report Analyst',
    // Chat input placeholder
    placeholder: 'Ask about metrics, trends, or risks in annual reports',
    // Empty state for a new analysis
    analysisStarterTitle: 'Start an annual report analysis',
    analysisStarterDesc: 'Choose a task or enter the company, reporting period, and financial question',
    analysisPrompts: {
      profitability: 'Analyze changes in revenue, gross margin, and net profit',
      cashFlow: 'Assess operating cash flow quality and its alignment with net profit',
      balanceSheet: 'Identify unusual changes in balance sheet items',
      statementLinkage: 'Check linkages across the three financial statements',
      trend: 'Compare core financial metrics over the past three years',
      auditRisk: 'Find audit opinions, material risks, and contingencies'
    },
    // Structured answer labels
    analysisConclusion: 'Annual Report Analysis',
    analysisBasis: 'Generated from parsed reports. Verify conclusions against cited evidence.',
    calculationEvidence: 'Financial Calculations',
    citationEvidence: 'Cited Evidence',
    analysisType: 'Report analysis',
    // Phase 2: report context and evidence workspace
    analysisScope: 'Current report scope',
    analysisMode: 'Analysis mode',
    selectReports: 'Select up to two reports',
    noReportSelected: 'No report selected; answers may search the entire knowledge base',
    singleReportMode: 'Single report',
    compareMode: 'Compare reports',
    generateComparisonQuestion: 'Create comparison question',
    comparisonPrompt:
      'Review the profitability, cash-flow quality, and balance-sheet structure of {companies} separately, then provide a cross-company analysis. List core metrics, differences, and risks in a table, with source evidence for every item.',
    evidenceDrawerTitle: 'Report evidence details',
    evidencePage: 'Page {page}',
    relevanceScore: 'Relevance',
    evidenceLocation: 'Source location',
    evidenceExcerpt: 'Matched excerpt',
    noEvidenceExcerpt: 'No source excerpt is available for this citation',
    openOriginalAtPage: 'Open source at this page',
    inspectEvidence: 'Inspect evidence on page {page}',
    // Copy success message
    copySuccess: 'Copied successfully',
    // Server busy message (shown when a message errors)
    serverBusy: 'Server busy, please try again later',
    // Connection status label
    wsStatus: 'Connection:',
    // Citation badge: table type label
    citationTable: 'Table',
    // Citation badge: text type label
    citationText: 'Text',
    // Calculation panel title
    calcTitle: 'Calculation Process',
    // Calculation result label
    calcResult: 'Result',
    // Calculation step n (named parameter n)
    calcStep: 'Step {n}',
    // Overall unit label for the result
    calcResultUnit: 'Overall Unit',
    // Open original document action
    openOriginal: 'Open Original',
    // User filter label (history page)
    userLabel: 'User',
    // Time filter label (history page)
    timeLabel: 'Time',
    // Download link fetching hint (named param name)
    downloadLoading: 'Fetching download link: {name}',
    // Download link opened success hint (named param name)
    downloadSuccess: 'Download link opened: {name}',
    // Download failed hint (named param name)
    downloadFailed: 'Download failed: {name}',
    // No download link available hint
    noDownloadUrl: 'No download link available',
    // Unknown error fallback
    unknownError: 'Unknown error',
    // Conversation list title
    conversationTitle: 'Conversations',
    // New conversation button
    newConversation: 'New report analysis',
    // Hint shown while the current conversation is still empty
    emptyConversationExists: 'Send a message in the current conversation before creating another one',
    // Empty conversation title
    newConversationTitle: 'New report analysis',
    // Delete conversation action
    deleteConversation: 'Delete Conversation',
    // Delete conversation confirmation
    deleteConversationConfirm: 'Delete this conversation?',
    // Cited document has no original file hint (e.g. eval data without file_upload record)
    noOriginal: 'No original document available for this citation',
    // Input shortcut: Enter to send
    enterToSend: 'Enter to send',
    // Input shortcut: Shift+Enter for newline
    shiftEnterNewline: 'Shift + Enter for newline',
    // Recent conversations group title
    recentConversations: 'Recent analyses'
  },
  kb: {
    // Parse status column title
    parseStatusTitle: 'Parse Status',
    // Parse status
    parseStatus: {
      // Pending
      pending: 'Pending',
      // Parsing
      parsing: 'Parsing',
      // Success
      success: 'Success',
      // Failed
      failed: 'Failed'
    },
    // Chunk count column title
    chunkCount: 'Parse Coverage',
    // Table chunk count (chunk composition tooltip)
    tableChunks: 'Table Blocks',
    // Total pages (chunk composition tooltip)
    totalPages: 'Pages',
    // Parse error info label
    parseError: 'Parse Error',
    // File list card title
    fileListTitle: 'Annual Report Library',
    // File name column
    fileName: 'Annual Report',
    // Annual report metadata
    financialReport: 'Financial report',
    securityCode: 'Security code',
    analysisReady: 'Ready for analysis',
    // File size column
    fileSize: 'Size',
    // Upload status column
    uploadStatus: 'Upload Status',
    // Org tag column
    orgTag: 'Org Tag',
    // Visibility column
    isPublic: 'Visibility',
    // Public badge
    public: 'Public',
    // Private badge
    private: 'Private',
    // Upload time column
    uploadTime: 'Upload Time',
    // Preview action
    preview: 'Preview',
    // Delete confirmation
    deleteConfirm: 'Delete this file?',
    // Search knowledge base button
    searchKnowledgeBase: 'Search reports',
    // Resume upload action
    resumeUpload: 'Resume',
    // Upload interrupted badge
    uploadInterrupted: 'Interrupted',
    // Upload completed badge
    completed: 'Completed',
    // File preview dialog title
    filePreview: 'File Preview',
    // Resume file mismatch hint
    fileMismatch: 'Uploaded file does not match',
    // Search dialog title
    searchTitle: 'Report Search',
    // topK parameter
    topK: 'topK',
    // Keyword parameter
    keyword: 'Keyword',
    // topK input placeholder
    topKPlaceholder: 'Enter topK',
    // Keyword input placeholder
    keywordPlaceholder: 'Enter keyword',
    // Source label
    source: 'Source',
    // Upload dialog title
    uploadTitle: 'Upload File',
    // File description field
    fileDesc: 'File',
    // Upload file button
    uploadFile: 'Choose file',
    // Save button
    save: 'Save',
    // Index selector (search param)
    index: 'Index',
    // Rerank toggle
    rerank: 'Rerank',
    // Production index option
    indexDefault: 'Production (knowledge_base)',
    // Qwen3 index option
    indexQwen3: 'Qwen3 (knowledge_base_qwen3)',
    // Download button
    download: 'Download',
    // Preview failed hint
    previewFailed: 'Preview failed',
    // Download failed hint
    downloadFailed: 'Download failed',
    // Download started hint
    downloadStarted: 'Download started',
    // Network error hint
    networkError: 'Network error',
    // File fingerprint hashing (MD5 phase)
    hashing: 'Hashing',
    // Upload submit failed hint
    uploadSubmitFailed: 'Upload failed, please check file and org tag'
  },
  admin: {
    // User list card title
    userList: 'User List',
    // Tag column
    tag: 'Tags',
    // Email column
    email: 'Email',
    // Enabled status column
    enabledStatus: 'Enabled',
    // Enabled badge
    enabled: 'Enabled',
    // Disabled badge
    disabled: 'Disabled',
    // Created at column
    createTime: 'Created At',
    // Last login column
    lastLoginTime: 'Last Login',
    // Assign org tags action
    assignOrgTags: 'Assign Org Tags',
    // Search keyword
    keyword: 'Keyword',
    // Search keyword placeholder
    keywordPlaceholder: 'Enter keyword',
    // Org tag (admin filter/form)
    orgTag: 'Org Tag',
    // Enabled status placeholder
    enabledStatusPlaceholder: 'Select status',
    // Org tag page card title
    orgTagTitle: 'Org Tags',
    // Tag name
    tagName: 'Tag Name',
    // Description
    description: 'Description',
    // Add child tag
    addChild: 'Add Child',
    // Delete tag confirmation
    deleteTagConfirm: 'Delete this tag?',
    // Tag ID prefix validation error
    tagIdPrivatePrefixError: 'Tag ID cannot start with PRIVATE_',
    // Operation success
    operateSuccess: 'Operation successful',
    // Tag ID
    tagId: 'Tag ID',
    // Tag ID placeholder
    tagIdPlaceholder: 'Enter tag ID',
    // Tag name placeholder
    tagNamePlaceholder: 'Enter tag name',
    // Parent tag
    parentTag: 'Parent Tag',
    // Tag description
    tagDescription: 'Tag Description',
    // Tag description placeholder
    tagDescriptionPlaceholder: 'Enter tag description',
    // Org tag settings dialog title
    orgTagSettingTitle: 'Org Tag Settings',
    // Username (read-only)
    username: 'Username',
    // Primary tag badge
    primaryTag: 'Primary Tag',
    // Set primary tag dialog title
    setPrimaryTagTitle: 'Set Primary Tag',
    // Set primary tag confirmation
    setPrimaryTagConfirm: 'Set this tag as primary?'
  },
  form: {
    required: 'Cannot be empty',
    userName: {
      required: 'Please enter user name',
      invalid: 'User name format is incorrect'
    },
    phone: {
      required: 'Please enter phone number',
      invalid: 'Phone number format is incorrect'
    },
    pwd: {
      required: 'Please enter password',
      invalid: '6-18 characters, including letters, numbers, and underscores'
    },
    confirmPwd: {
      required: 'Please enter password again',
      invalid: 'The two passwords are inconsistent'
    },
    code: {
      required: 'Please enter verification code',
      invalid: 'Verification code format is incorrect'
    },
    email: {
      required: 'Please enter email',
      invalid: 'Email format is incorrect'
    }
  },
  dropdown: {
    closeCurrent: 'Close Current',
    closeOther: 'Close Other',
    closeLeft: 'Close Left',
    closeRight: 'Close Right',
    closeAll: 'Close All'
  },
  icon: {
    themeConfig: 'Theme Configuration',
    themeSchema: 'Theme Schema',
    lang: 'Switch Language',
    fullscreen: 'Fullscreen',
    fullscreenExit: 'Exit Fullscreen',
    reload: 'Reload Page',
    collapse: 'Collapse Menu',
    expand: 'Expand Menu',
    pin: 'Pin',
    unpin: 'Unpin'
  },
  datatable: {
    itemCount: 'Total {total} items'
  }
};

export default local;
