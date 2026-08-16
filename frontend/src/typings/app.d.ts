/** The global namespace for the app */
declare namespace App {
  /** Theme namespace */
  namespace Theme {
    type ColorPaletteNumber = import('@sa/color').ColorPaletteNumber;

    /** Theme setting */
    interface ThemeSetting {
      /** Theme scheme */
      themeScheme: UnionKey.ThemeScheme;
      /** grayscale mode */
      grayscale: boolean;
      /** colour weakness mode */
      colourWeakness: boolean;
      /** Whether to recommend color */
      recommendColor: boolean;
      /** Theme color */
      themeColor: string;
      /** Other color */
      otherColor: OtherColor;
      /** Whether info color is followed by the primary color */
      isInfoFollowPrimary: boolean;
      /** Reset cache strategy */
      resetCacheStrategy: UnionKey.ResetCacheStrategy;
      /** Layout */
      layout: {
        /** Layout mode */
        mode: UnionKey.ThemeLayoutMode;
        /** Scroll mode */
        scrollMode: UnionKey.ThemeScrollMode;
        /**
         * Whether to reverse the horizontal mix
         *
         * if true, the vertical child level menus in left and horizontal first level menus in top
         */
        reverseHorizontalMix: boolean;
      };
      /** Page */
      page: {
        /** Whether to show the page transition */
        animate: boolean;
        /** Page animate mode */
        animateMode: UnionKey.ThemePageAnimateMode;
      };
      /** Header */
      header: {
        /** Header height */
        height: number;
        /** Header breadcrumb */
        breadcrumb: {
          /** Whether to show the breadcrumb */
          visible: boolean;
          /** Whether to show the breadcrumb icon */
          showIcon: boolean;
        };
        /** Multilingual */
        multilingual: {
          /** Whether to show the multilingual */
          visible: boolean;
        };
      };
      /** Tab */
      tab: {
        /** Whether to show the tab */
        visible: boolean;
        /**
         * Whether to cache the tab
         *
         * If cache, the tabs will get from the local storage when the page is refreshed
         */
        cache: boolean;
        /** Tab height */
        height: number;
        /** Tab mode */
        mode: UnionKey.ThemeTabMode;
      };
      /** Fixed header and tab */
      fixedHeaderAndTab: boolean;
      /** Sider */
      sider: {
        /** Inverted sider */
        inverted: boolean;
        /** Sider width */
        width: number;
        /** Collapsed sider width */
        collapsedWidth: number;
        /** Sider width when the layout is 'vertical-mix' or 'horizontal-mix' */
        mixWidth: number;
        /** Collapsed sider width when the layout is 'vertical-mix' or 'horizontal-mix' */
        mixCollapsedWidth: number;
        /** Child menu width when the layout is 'vertical-mix' or 'horizontal-mix' */
        mixChildMenuWidth: number;
      };
      /** Footer */
      footer: {
        /** Whether to show the footer */
        visible: boolean;
        /** Whether fixed the footer */
        fixed: boolean;
        /** Footer height */
        height: number;
        /** Whether float the footer to the right when the layout is 'horizontal-mix' */
        right: boolean;
      };
      /** Watermark */
      watermark: {
        /** Whether to show the watermark */
        visible: boolean;
        /** Watermark text */
        text: string;
      };
      /** define some theme settings tokens, will transform to css variables */
      tokens: {
        light: ThemeSettingToken;
        dark?: {
          [K in keyof ThemeSettingToken]?: Partial<ThemeSettingToken[K]>;
        };
      };
    }

    interface OtherColor {
      info: string;
      success: string;
      warning: string;
      error: string;
    }

    interface ThemeColor extends OtherColor {
      primary: string;
    }

    type ThemeColorKey = keyof ThemeColor;

    type ThemePaletteColor = {
      [key in ThemeColorKey | `${ThemeColorKey}-${ColorPaletteNumber}`]: string;
    };

    type BaseToken = Record<string, Record<string, string>>;

    interface ThemeSettingTokenColor {
      /** the progress bar color, if not set, will use the primary color */
      nprogress?: string;
      container: string;
      layout: string;
      inverted: string;
      'base-text': string;
    }

    interface ThemeSettingTokenBoxShadow {
      header: string;
      sider: string;
      tab: string;
    }

    interface ThemeSettingToken {
      colors: ThemeSettingTokenColor;
      boxShadow: ThemeSettingTokenBoxShadow;
    }

    type ThemeTokenColor = ThemePaletteColor & ThemeSettingTokenColor;

    /** Theme token CSS variables */
    type ThemeTokenCSSVars = {
      colors: ThemeTokenColor & { [key: string]: string };
      boxShadow: ThemeSettingTokenBoxShadow & { [key: string]: string };
    };
  }

  /** Global namespace */
  namespace Global {
    type VNode = import('vue').VNode;
    type RouteLocationNormalizedLoaded = import('vue-router').RouteLocationNormalizedLoaded;
    type RouteKey = import('@elegant-router/types').RouteKey;
    type RouteMap = import('@elegant-router/types').RouteMap;
    type RoutePath = import('@elegant-router/types').RoutePath;
    type LastLevelRouteKey = import('@elegant-router/types').LastLevelRouteKey;

    /** The router push options */
    type RouterPushOptions = {
      query?: Record<string, string>;
      params?: Record<string, string>;
    };

    /** The global header props */
    interface HeaderProps {
      /** Whether to show the logo */
      showLogo?: boolean;
      /** Whether to show the menu toggler */
      showMenuToggler?: boolean;
      /** Whether to show the menu */
      showMenu?: boolean;
    }

    /** The global menu */
    type Menu = {
      /**
       * The menu key
       *
       * Equal to the route key
       */
      key: string;
      /** The menu label */
      label: string;
      /** The menu i18n key */
      i18nKey?: I18n.I18nKey | null;
      /** The route key */
      routeKey: RouteKey;
      /** The route path */
      routePath: RoutePath;
      /** The menu icon */
      icon?: () => VNode;
      /** The menu children */
      children?: Menu[];
    };

    type Breadcrumb = Omit<Menu, 'children'> & {
      options?: Breadcrumb[];
    };

    /** Tab route */
    type TabRoute = Pick<RouteLocationNormalizedLoaded, 'name' | 'path' | 'meta'> &
      Partial<Pick<RouteLocationNormalizedLoaded, 'fullPath' | 'query' | 'matched'>>;

    /** The global tab */
    type Tab = {
      /** The tab id */
      id: string;
      /** The tab label */
      label: string;
      /**
       * The new tab label
       *
       * If set, the tab label will be replaced by this value
       */
      newLabel?: string;
      /**
       * The old tab label
       *
       * when reset the tab label, the tab label will be replaced by this value
       */
      oldLabel?: string;
      /** The tab route key */
      routeKey: LastLevelRouteKey;
      /** The tab route path */
      routePath: RouteMap[LastLevelRouteKey];
      /** The tab route full path */
      fullPath: string;
      /** The tab fixed index */
      fixedIndex?: number | null;
      /**
       * Tab icon
       *
       * Iconify icon
       */
      icon?: string;
      /**
       * Tab local icon
       *
       * Local icon
       */
      localIcon?: string;
      /** I18n key */
      i18nKey?: I18n.I18nKey | null;
    };

    /** Form rule */
    type FormRule = import('naive-ui').FormItemRule;

    /** The global dropdown key */
    type DropdownKey = 'closeCurrent' | 'closeOther' | 'closeLeft' | 'closeRight' | 'closeAll';
  }

  /**
   * I18n namespace
   *
   * Locales type
   */
  namespace I18n {
    type RouteKey = import('@elegant-router/types').RouteKey;

    type LangType = 'en-US' | 'zh-CN';

    type LangOption = {
      label: string;
      key: LangType;
    };

    type I18nRouteKey = Exclude<RouteKey, 'root' | 'not-found'>;

    type FormMsg = {
      required: string;
      invalid: string;
    };

    type Schema = {
      system: {
        title: string;
        /** 侧边栏品牌副标题 */
        desc: string;
        updateTitle: string;
        updateContent: string;
        updateConfirm: string;
        updateCancel: string;
      };
      common: {
        action: string;
        add: string;
        addSuccess: string;
        backToHome: string;
        batchDelete: string;
        cancel: string;
        close: string;
        check: string;
        expandColumn: string;
        columnSetting: string;
        config: string;
        confirm: string;
        delete: string;
        deleteSuccess: string;
        confirmDelete: string;
        edit: string;
        warning: string;
        error: string;
        index: string;
        keywordSearch: string;
        logout: string;
        logoutConfirm: string;
        navigation: string;
        userInfo: string;
        settings: string;
        lookForward: string;
        modify: string;
        modifySuccess: string;
        noData: string;
        operate: string;
        pleaseCheckValue: string;
        refresh: string;
        reset: string;
        search: string;
        switch: string;
        tip: string;
        trigger: string;
        update: string;
        updateSuccess: string;
        userCenter: string;
        yesOrNo: {
          yes: string;
          no: string;
        };
      };
      request: {
        logout: string;
        logoutMsg: string;
        logoutWithModal: string;
        logoutWithModalMsg: string;
        refreshToken: string;
        tokenExpired: string;
      };
      theme: {
        themeSchema: { title: string } & Record<UnionKey.ThemeScheme, string>;
        grayscale: string;
        colourWeakness: string;
        layoutMode: { title: string; reverseHorizontalMix: string } & Record<UnionKey.ThemeLayoutMode, string>;
        recommendColor: string;
        recommendColorDesc: string;
        themeColor: {
          title: string;
          followPrimary: string;
        } & Theme.ThemeColor;
        scrollMode: { title: string } & Record<UnionKey.ThemeScrollMode, string>;
        page: {
          animate: string;
          mode: { title: string } & Record<UnionKey.ThemePageAnimateMode, string>;
        };
        fixedHeaderAndTab: string;
        header: {
          height: string;
          breadcrumb: {
            visible: string;
            showIcon: string;
          };
          multilingual: {
            visible: string;
          };
        };
        tab: {
          visible: string;
          cache: string;
          height: string;
          mode: { title: string } & Record<UnionKey.ThemeTabMode, string>;
        };
        sider: {
          inverted: string;
          width: string;
          collapsedWidth: string;
          mixWidth: string;
          mixCollapsedWidth: string;
          mixChildMenuWidth: string;
        };
        footer: {
          visible: string;
          fixed: string;
          height: string;
          right: string;
        };
        watermark: {
          visible: string;
          text: string;
        };
        themeDrawerTitle: string;
        pageFunTitle: string;
        resetCacheStrategy: { title: string } & Record<UnionKey.ResetCacheStrategy, string>;
        configOperation: {
          copyConfig: string;
          copySuccessMsg: string;
          resetConfig: string;
          resetSuccessMsg: string;
        };
      };
      route: Record<I18nRouteKey, string>;
      page: {
        login: {
          common: {
            loginOrRegister: string;
            login: string;
            register: string;
            userNamePlaceholder: string;
            phonePlaceholder: string;
            codePlaceholder: string;
            passwordPlaceholder: string;
            confirmPasswordPlaceholder: string;
            codeLogin: string;
            confirm: string;
            back: string;
            validateSuccess: string;
            loginSuccess: string;
            welcomeBack: string;
            /** 登录协议同意声明 */
            agree: string;
            /** 用户协议 */
            protocol: string;
            /** 隐私政策 */
            policy: string;
            /** 注册成功 */
            registerSuccess: string;
          };
          pwdLogin: {
            title: string;
            rememberMe: string;
            forgetPassword: string;
            register: string;
            otherAccountLogin: string;
            otherLoginMode: string;
            superAdmin: string;
            admin: string;
            user: string;
          };
          codeLogin: {
            title: string;
            getCode: string;
            reGetCode: string;
            sendCodeSuccess: string;
            imageCodePlaceholder: string;
          };
          register: {
            title: string;
            agreement: string;
            protocol: string;
            policy: string;
          };
          resetPwd: {
            title: string;
          };
          bindWeChat: {
            title: string;
          };
        };
      };
      chat: {
        /** 聊天消息中的助手名称 */
        assistantName: string;
        /** 聊天输入框占位文案 */
        placeholder: string;
        /** 新会话空状态 */
        analysisStarterTitle: string;
        analysisStarterDesc: string;
        analysisPrompts: {
          profitability: string;
          cashFlow: string;
          balanceSheet: string;
          statementLinkage: string;
          trend: string;
          auditRisk: string;
        };
        /** 回答结构标签 */
        analysisConclusion: string;
        analysisBasis: string;
        calculationEvidence: string;
        citationEvidence: string;
        analysisType: string;
        /** 第二阶段：财报范围、对比模式与证据抽屉 */
        analysisScope: string;
        analysisMode: string;
        selectReports: string;
        noReportSelected: string;
        singleReportMode: string;
        compareMode: string;
        generateComparisonQuestion: string;
        comparisonPrompt: string;
        evidenceDrawerTitle: string;
        evidencePage: string;
        relevanceScore: string;
        evidenceLocation: string;
        evidenceExcerpt: string;
        noEvidenceExcerpt: string;
        openOriginalAtPage: string;
        inspectEvidence: string;
        /** 复制成功提示 */
        copySuccess: string;
        /** 服务器繁忙提示（消息出错时） */
        serverBusy: string;
        /** 连接状态标签 */
        wsStatus: string;
        /** 引用角标：表格类型标识 */
        citationTable: string;
        /** 引用角标：文本类型标识 */
        citationText: string;
        /** 计算面板标题 */
        calcTitle: string;
        /** 计算结果标签 */
        calcResult: string;
        /** 计算过程第 n 步（命名参数 n） */
        calcStep: string;
        /** 结果整体单位标签 */
        calcResultUnit: string;
        /** 打开原文操作 */
        openOriginal: string;
        /** 用户筛选标签（历史记录页） */
        userLabel: string;
        /** 时间筛选标签（历史记录页） */
        timeLabel: string;
        /** 下载链接获取中提示（命名参数 name） */
        downloadLoading: string;
        /** 下载链接打开成功提示（命名参数 name） */
        downloadSuccess: string;
        /** 下载失败提示（命名参数 name） */
        downloadFailed: string;
        /** 未获取到下载链接提示 */
        noDownloadUrl: string;
        /** 未知错误兜底文案 */
        unknownError: string;
        /** 会话列表标题 */
        conversationTitle: string;
        /** 新建会话按钮 */
        newConversation: string;
        /** 当前空会话未产生实际对话时的提示 */
        emptyConversationExists: string;
        /** 空会话标题 */
        newConversationTitle: string;
        /** 删除会话操作 */
        deleteConversation: string;
        /** 删除会话确认文案 */
        deleteConversationConfirm: string;
        /** 引用文档无原文可查看提示（如评测数据无 file_upload 记录） */
        noOriginal: string;
        /** 输入框快捷键提示：Enter 发送 */
        enterToSend: string;
        /** 输入框快捷键提示：Shift+Enter 换行 */
        shiftEnterNewline: string;
        /** 历史会话分组标题 */
        recentConversations: string;
      };
      kb: {
        /** 解析状态列标题 */
        parseStatusTitle: string;
        /** 解析状态 */
        parseStatus: {
          /** 待解析 */
          pending: string;
          /** 解析中 */
          parsing: string;
          /** 解析成功 */
          success: string;
          /** 解析失败 */
          failed: string;
        };
        /** 分块数列标题 */
        chunkCount: string;
        /** 表格分块数（分块构成 tooltip） */
        tableChunks: string;
        /** 总页数（分块构成 tooltip） */
        totalPages: string;
        /** 解析错误信息标签 */
        parseError: string;
        /** 文件列表卡片标题 */
        fileListTitle: string;
        /** 文件名列 */
        fileName: string;
        /** 财报文件元信息 */
        financialReport: string;
        securityCode: string;
        analysisReady: string;
        /** 文件大小列 */
        fileSize: string;
        /** 上传状态列 */
        uploadStatus: string;
        /** 组织标签列 */
        orgTag: string;
        /** 是否公开列 */
        isPublic: string;
        /** 公开标记 */
        public: string;
        /** 私有标记 */
        private: string;
        /** 上传时间列 */
        uploadTime: string;
        /** 预览操作 */
        preview: string;
        /** 删除确认文案 */
        deleteConfirm: string;
        /** 检索知识库按钮 */
        searchKnowledgeBase: string;
        /** 续传操作 */
        resumeUpload: string;
        /** 上传中断标记 */
        uploadInterrupted: string;
        /** 上传完成标记 */
        completed: string;
        /** 文件预览弹窗标题 */
        filePreview: string;
        /** 续传时文件不一致提示 */
        fileMismatch: string;
        /** 检索弹窗标题 */
        searchTitle: string;
        /** topK 参数 */
        topK: string;
        /** 关键字参数 */
        keyword: string;
        /** topK 输入占位 */
        topKPlaceholder: string;
        /** 关键字输入占位 */
        keywordPlaceholder: string;
        /** 来源标记 */
        source: string;
        /** 上传弹窗标题 */
        uploadTitle: string;
        /** 标签描述字段 */
        fileDesc: string;
        /** 上传文件按钮 */
        uploadFile: string;
        /** 保存按钮 */
        save: string;
        /** 索引选择（检索参数） */
        index: string;
        /** 启用精排开关 */
        rerank: string;
        /** 生产索引选项 */
        indexDefault: string;
        /** Qwen3 索引选项 */
        indexQwen3: string;
        /** 下载按钮 */
        download: string;
        /** 预览失败提示 */
        previewFailed: string;
        /** 下载失败提示 */
        downloadFailed: string;
        /** 开始下载提示 */
        downloadStarted: string;
        /** 网络错误提示 */
        networkError: string;
        /** 文件指纹校验中（MD5 计算阶段） */
        hashing: string;
        /** 上传提交失败提示（校验失败/入队异常） */
        uploadSubmitFailed: string;
      };
      admin: {
        /** 用户列表卡片标题 */
        userList: string;
        /** 标签列 */
        tag: string;
        /** 邮箱列 */
        email: string;
        /** 启用状态列 */
        enabledStatus: string;
        /** 已启用 */
        enabled: string;
        /** 已禁用 */
        disabled: string;
        /** 创建时间列 */
        createTime: string;
        /** 最后登录时间列 */
        lastLoginTime: string;
        /** 分配组织标签操作 */
        assignOrgTags: string;
        /** 搜索关键词 */
        keyword: string;
        /** 搜索关键词占位 */
        keywordPlaceholder: string;
        /** 组织标签（管理页筛选/表单） */
        orgTag: string;
        /** 启用状态占位 */
        enabledStatusPlaceholder: string;
        /** 组织标签页卡片标题 */
        orgTagTitle: string;
        /** 标签名称 */
        tagName: string;
        /** 描述 */
        description: string;
        /** 新增下级 */
        addChild: string;
        /** 删除标签确认 */
        deleteTagConfirm: string;
        /** 标签Id前缀校验错误 */
        tagIdPrivatePrefixError: string;
        /** 操作成功 */
        operateSuccess: string;
        /** 标签Id */
        tagId: string;
        /** 标签Id占位 */
        tagIdPlaceholder: string;
        /** 标签名称占位 */
        tagNamePlaceholder: string;
        /** 所属标签 */
        parentTag: string;
        /** 标签描述 */
        tagDescription: string;
        /** 标签描述占位 */
        tagDescriptionPlaceholder: string;
        /** 组织标签设置弹窗标题 */
        orgTagSettingTitle: string;
        /** 用户名（只读） */
        username: string;
        /** 主标签标记 */
        primaryTag: string;
        /** 设置主标签弹窗标题 */
        setPrimaryTagTitle: string;
        /** 设置主标签确认文案 */
        setPrimaryTagConfirm: string;
      };
      form: {
        required: string;
        userName: FormMsg;
        phone: FormMsg;
        pwd: FormMsg;
        confirmPwd: FormMsg;
        code: FormMsg;
        email: FormMsg;
      };
      dropdown: Record<Global.DropdownKey, string>;
      icon: {
        themeConfig: string;
        themeSchema: string;
        lang: string;
        fullscreen: string;
        fullscreenExit: string;
        reload: string;
        collapse: string;
        expand: string;
        pin: string;
        unpin: string;
      };
      datatable: {
        itemCount: string;
      };
    };

    type GetI18nKey<T extends Record<string, unknown>, K extends keyof T = keyof T> = K extends string
      ? T[K] extends Record<string, unknown>
        ? `${K}.${GetI18nKey<T[K]>}`
        : K
      : never;

    type I18nKey = GetI18nKey<Schema>;

    type TranslateOptions<Locales extends string> = import('vue-i18n').TranslateOptions<Locales>;

    interface $T {
      (key: I18nKey): string;
      (key: I18nKey, plural: number, options?: TranslateOptions<LangType>): string;
      (key: I18nKey, defaultMsg: string, options?: TranslateOptions<I18nKey>): string;
      (key: I18nKey, list: unknown[], options?: TranslateOptions<I18nKey>): string;
      (key: I18nKey, list: unknown[], plural: number): string;
      (key: I18nKey, list: unknown[], defaultMsg: string): string;
      (key: I18nKey, named: Record<string, unknown>, options?: TranslateOptions<LangType>): string;
      (key: I18nKey, named: Record<string, unknown>, plural: number): string;
      (key: I18nKey, named: Record<string, unknown>, defaultMsg: string): string;
    }
  }

  /** Service namespace */
  namespace Service {
    /** Other baseURL key */
    type OtherBaseURLKey = 'api' | 'ws';

    interface ServiceConfigItem {
      /** The backend service base url */
      baseURL: string;
      /** The proxy pattern of the backend service base url */
      proxyPattern: string;
    }

    interface OtherServiceConfigItem extends ServiceConfigItem {
      key: OtherBaseURLKey;
    }

    /** The backend service config */
    interface ServiceConfig extends ServiceConfigItem {
      /** Other backend service config */
      other: OtherServiceConfigItem[];
    }

    interface SimpleServiceConfig extends Pick<ServiceConfigItem, 'baseURL'> {
      other: Record<OtherBaseURLKey, string>;
    }

    /** The backend service response data */
    type Response<T = unknown> = {
      /** The backend service response code */
      code: string;
      /** The backend service response message */
      message: string;
      /** The backend service response data */
      data: T;
    };

    /** The demo backend service response data */
    type DemoResponse<T = unknown> = {
      /** The backend service response code */
      status: string;
      /** The backend service response message */
      message: string;
      /** The backend service response data */
      result: T;
    };
  }
}
