/**
 * Namespace Api
 *
 * All backend api type
 */
declare namespace Api {
  namespace Common {
    /** common params of paginating */
    interface PaginatingCommonParams {
      /** current page number */
      page?: number;
      number: number;
      /** page size */
      size?: number;
      /** total count */
      totalElements: number;
    }

    /** common params of paginating query list data */
    interface PaginatingQueryRecord<T = any> extends PaginatingCommonParams {
      data: T[];
      content: T[];
    }

    /** common search params of table */
    type CommonSearchParams = Pick<Common.PaginatingCommonParams, 'page' | 'size'>;
  }

  /**
   * namespace Auth
   *
   * backend api module: "auth"
   */
  namespace Auth {
    interface LoginToken {
      token: string;
      refreshToken: string;
    }

    interface UserInfo {
      id: number;
      username: string;
      role: 'USER' | 'ADMIN';
      orgTags: string[];
      primaryOrg: string;
    }
  }

  /**
   * namespace Route
   *
   * backend api module: "route"
   */
  namespace Route {
    type ElegantConstRoute = import('@elegant-router/types').ElegantConstRoute;

    interface MenuRoute extends ElegantConstRoute {
      id: string;
    }

    interface UserRoute {
      routes: MenuRoute[];
      home: import('@elegant-router/types').LastLevelRouteKey;
    }
  }

  namespace OrgTag {
    interface Item {
      tagId: string;
      name: string;
      description: string;
      parentTag: string | null;
      children?: Item[];
    }

    type List = Common.PaginatingQueryRecord<Item>;

    type Details = Pick<Item, 'tagId' | 'name' | 'description'>;
    type Mine = {
      orgTags: string[];
      primaryOrg: string;
      orgTagDetails: Details[];
    };
  }

  namespace User {
    type SearchParams = CommonType.RecordNullable<
      Common.CommonSearchParams & {
        keyword: string;
        orgTag: string;
        status: number;
      }
    >;

    type Item = {
      userId: string;
      username: string;
      email: string;
      status: number;
      orgTags: Pick<OrgTag.Item, 'tagId' | 'name'>[];
      primaryOrg: string;
      createTime: string;
      lastLoginTime: string;
    };

    type List = Common.PaginatingQueryRecord<Item>;
  }

  namespace KnowledgeBase {
    interface SearchParams {
      userId: string;
      query: string;
      topK: number;
      /** 是否启用 Qwen3-Reranker 精排（A/B 评测新旧两路对比） */
      rerankEnabled?: boolean;
      /** 目标索引：knowledge_base / knowledge_base_qwen3 */
      index?: string;
    }

    interface SearchResult {
      fileMd5: string;
      chunkId: number;
      textContent: string;
      score: number;
      fileName: string;
      /** 上传用户 ID */
      userId?: string;
      /** 组织标签 */
      orgTag?: string;
      /** 是否公开 */
      isPublic?: boolean;
      /** 块类型：paragraph / table */
      blockType?: 'paragraph' | 'table';
      /** 标题层级路径 */
      headingPath?: string;
      /** 物理页号（1 基） */
      pageNo?: number;
      /** 表格 Markdown 原文（table 块非空） */
      tableMarkdown?: string;
      /** 父块 chunkId */
      parentChunkId?: number;
      /** KNN 向量路分数（0-1） */
      knnScore?: number;
      /** BM25 关键词路分数（归一化 0-1） */
      bm25Score?: number;
      /** Reranker 精排分数（未精排为 null） */
      rerankScore?: number;
      /** query 命中的指标/年份词（<mark> 高亮） */
      hitTerms?: string[];
    }

    interface UploadState {
      tasks: UploadTask[];
      activeUploads: Set<string>; // 当前正在上传的任务ID
    }

    interface Form {
      orgTag: string | null;
      orgTagName: string | null;
      isPublic: boolean;
      fileList: import('naive-ui').UploadFileInfo[];
    }

    interface UploadTask {
      /** 前端本地唯一任务 ID（判重/定位用；Vue 响应式代理会破坏对象引用比较，必须用 id 判断身份） */
      taskId?: string;
      file: File;
      chunk: Blob | null;
      fileMd5: string;
      chunkIndex: number;
      totalSize: number;
      fileName: string;
      orgTag: string | null;
      orgTagName?: string | null;
      public: boolean;
      isPublic: boolean;
      uploadedChunks: number[];
      progress: number;
      status: UploadStatus;
      createdAt?: string;
      mergedAt?: string;
      requestIds?: string[]; // 请求ID，用于取消上传
      /** 解析状态（01/02 回写）：pending | parsing | success | failed，缺字段显示 "-" */
      parseStatus?: 'pending' | 'parsing' | 'success' | 'failed';
      /** 解析失败时的错误信息（parseStatus === 'failed' 时展示） */
      errorMsg?: string;
      /** 总分块数 */
      chunkCount?: number;
      /** 表格分块数 */
      tableChunks?: number;
      /** 总页数 */
      totalPages?: number;
    }
    type List = Common.PaginatingQueryRecord<UploadTask>;

    type Merge = Pick<UploadTask, 'fileMd5' | 'fileName'>;

    interface Progress {
      uploaded: number[];
      progress: number;
      totalChunks: number;
    }

    interface Result {
      objectUrl: string;
      fileSize: number;
    }
  }

  namespace Chat {
    interface Input {
      message: string;
      conversationId?: string;
    }

    interface Output {
      chunk: string;
    }

    interface Conversation {
      conversationId: string;
    }

    /** 会话列表条目 */
    interface ConversationItem {
      conversationId: string;
      /** 会话标题（第一条 user 消息前 30 字，空会话为"新会话"） */
      title: string;
      /** 创建时间（第一条消息时间戳，可能为空） */
      createdAt?: string;
    }

    /** 会话列表响应 */
    interface ConversationList {
      list: ConversationItem[];
      /** 当前会话 ID */
      current: string;
    }

    /**
     * 引用溯源条目（WS citation 帧载荷，chunkId 去重、score 降序、上限 5）
     */
    interface Citation {
      /** 分块 ID（唯一去重键） */
      chunkId: number;
      /** 文件 MD5，用于打开原文 */
      fileMd5: string;
      /** 源文件名 */
      fileName: string;
      /** 物理页码（1 基，与 blocks[].pageNo 同源） */
      pageNo: number;
      /** 标题路径，如 "第十节 财务报告" */
      headingPath?: string;
      /** 块类型：段落或表格 */
      blockType: 'paragraph' | 'table';
      /** 命中片段摘要（≤200 字，06 截取下发） */
      snippet: string;
      /** 相关度分数 0-1 */
      score: number;
      /** 命中词列表，用于 snippet 高亮；缺失则不高亮 */
      hitTerms?: string[];
    }

    /**
     * 计算过程单步（WS calc 帧 steps 元素，逐步带单位）
     */
    interface CalcStep {
      /** 步骤描述，如 "营业总收入 = 4,110.5万元" */
      step: string;
      /** 步骤数值 */
      value: number | null;
      /** 步骤单位，如 "元"；可为空串 */
      unit: string;
    }

    interface Message {
      role: 'user' | 'assistant';
      content: string;
      status?: 'pending' | 'loading' | 'finished' | 'error';
      timestamp?: string;
      /** WS start 帧下发的消息 ID，用于按 msgId 定位消息挂载结构化数据 */
      msgId?: string;
      /** 引用溯源角标数据（WS citation 帧） */
      citations?: Citation[];
      /** 计算过程步骤（WS calc 帧 steps） */
      calcSteps?: CalcStep[];
      /** 计算结果（WS calc 帧 result；计算失败时为 null） */
      calcResult?: number | null;
      /** 结果整体单位（WS calc 帧 unit，如 "%"） */
      calcUnit?: string;
    }

    interface Token {
      cmdToken: string;
    }
  }

  namespace Document {
    interface DownloadResponse {
      fileName: string;
      downloadUrl: string;
      fileSize: number;
    }

    /**
     * 打开原文接口响应（GET /api/v1/documents/preview）
     *
     * fileMd5+pageNo 与 fileName+token 二选一；previewUrl 优先用于新窗口打开，
     * content 兼容旧 file-preview.vue 消费者
     */
    interface PreviewResponse {
      fileName?: string;
      /** 预览地址，前端 window.open(previewUrl#page=N) 定位物理页 */
      previewUrl?: string;
      /** 纯文本内容（兼容旧消费者） */
      content?: string;
      /** 指定页的入库原文片段，用于恢复旧会话引用 */
      snippet?: string;
      fileSize?: number;
    }
  }
}
