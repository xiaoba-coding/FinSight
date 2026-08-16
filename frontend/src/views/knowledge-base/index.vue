<script setup lang="tsx">
import type { UploadFileInfo } from 'naive-ui';
import { NButton, NEllipsis, NModal, NPopconfirm, NPopover, NProgress, NSpin, NTag, NUpload } from 'naive-ui';
import { uploadAccept } from '@/constants/common';
import { fetchDeleteDocument, fetchUploadList, fetchUploadStatus } from '@/service/api';
import { UploadStatus } from '@/enum';
import { $t } from '@/locales';
import SvgIcon from '@/components/custom/svg-icon.vue';
import FilePreview from '@/components/custom/file-preview.vue';
import UploadDialog from './modules/upload-dialog.vue';
import SearchDialog from './modules/search-dialog.vue';

const appStore = useAppStore();

// 文件预览相关状态
const previewVisible = ref(false);
const previewFileName = ref('');
const previewFileMd5 = ref('');

function apiFn() {
  return fetchUploadList();
}

function renderIcon(fileName: string) {
  const ext = getFileExt(fileName);
  if (ext) {
    if (uploadAccept.split(',').includes(`.${ext}`)) return <SvgIcon localIcon={ext} class="mx-4 text-12" />;
    return <SvgIcon localIcon="dflt" class="mx-4 text-12" />;
  }
  return null;
}

/** 从已有文件名提取可靠的财报身份信息；没有依据时不猜测公司名或报告期。 */
function getFinancialReportMeta(fileName: string) {
  const stem = fileName.replace(/\.[^.]+$/, '');
  const securityCode = stem.match(/(?:^|\D)([036]\d{5})(?:\D|$)/)?.[1];
  const year = stem.match(/(?:19|20)\d{2}/)?.[0];
  const reportType = /(?:年报|年度报告|annual)/i.test(stem) ? $t('kb.financialReport') : '';
  const details = [securityCode ? `${$t('kb.securityCode')} ${securityCode}` : '', year, reportType].filter(Boolean);

  return details.length ? details.join(' · ') : $t('kb.financialReport');
}

// 处理文件预览
function handleFilePreview(fileName: string, fileMd5?: string) {
  previewFileName.value = fileName;
  previewFileMd5.value = fileMd5 ?? '';
  previewVisible.value = true;
}

// 关闭文件预览
function closeFilePreview() {
  previewVisible.value = false;
  previewFileName.value = '';
  previewFileMd5.value = '';
}

const { columns, columnChecks, data, getData, loading } = useTable({
  apiFn,
  immediate: false,
  columns: () => [
    {
      key: 'fileName',
      title: $t('kb.fileName'),
      minWidth: 360,
      render: row => (
        <div class="flex items-center">
          {renderIcon(row.fileName)}
          <div class="min-w-0 flex flex-col gap-1 py-1">
            <NEllipsis lineClamp={1} tooltip>
              <span
                class="cursor-pointer transition-colors hover:text-primary"
                onClick={() => handleFilePreview(row.fileName, row.fileMd5)}
              >
                {row.fileName}
              </span>
            </NEllipsis>
            <div class="flex items-center gap-2 text-11px color-gray-500">
              <span>{getFinancialReportMeta(row.fileName)}</span>
              {row.parseStatus === 'success' ? (
                <NTag type="success" size="small" bordered={false}>
                  {$t('kb.analysisReady')}
                </NTag>
              ) : null}
            </div>
          </div>
        </div>
      )
    },
    {
      key: 'totalSize',
      title: $t('kb.fileSize'),
      width: 100,
      render: row => fileSize(row.totalSize)
    },
    {
      key: 'status',
      title: $t('kb.uploadStatus'),
      width: 120,
      render: row => renderStatus(row)
    },
    {
      key: 'parseStatus',
      title: $t('kb.parseStatusTitle'),
      width: 110,
      render: row => renderParseStatus(row)
    },
    {
      key: 'chunkCount',
      title: $t('kb.chunkCount'),
      width: 90,
      render: row => renderChunkCount(row)
    },
    {
      key: 'orgTagName',
      title: $t('kb.orgTag'),
      width: 150,
      ellipsis: { tooltip: true, lineClamp: 2 }
    },
    {
      key: 'isPublic',
      title: $t('kb.isPublic'),
      width: 100,
      render: row =>
        row.public || row.isPublic ? (
          <NTag type="success">{$t('kb.public')}</NTag>
        ) : (
          <NTag type="warning">{$t('kb.private')}</NTag>
        )
    },
    {
      key: 'createdAt',
      title: $t('kb.uploadTime'),
      width: 100,
      render: row => dayjs(row.createdAt).format('YYYY-MM-DD')
    },
    {
      key: 'operate',
      title: $t('common.operate'),
      width: 180,
      render: row => (
        <div class="flex gap-4">
          {renderResumeUploadButton(row)}
          <NButton type="primary" ghost size="small" onClick={() => handleFilePreview(row.fileName, row.fileMd5)}>
            {$t('kb.preview')}
          </NButton>
          <NPopconfirm onPositiveClick={() => handleDelete(row.fileMd5)}>
            {{
              default: () => $t('kb.deleteConfirm'),
              trigger: () => (
                <NButton type="error" ghost size="small">
                  {$t('common.delete')}
                </NButton>
              )
            }}
          </NPopconfirm>
        </div>
      )
    }
  ]
});

const store = useKnowledgeBaseStore();
const { tasks } = storeToRefs(store);
onMounted(async () => {
  await getList();
  restartPolling();
});

/** 将后端列表合并进 tasks（保留本地上传中的 File 对象，避免中断续传信息丢失） */
function mergeTasks(list: Api.KnowledgeBase.UploadTask[]) {
  // 空列表不清空本地任务：getList/轮询可能先于上传任务入队完成，
  // 清空会把刚 push 的上传任务删掉导致上传中断（updatedTask undefined）
  if (list.length === 0) return;

  list.forEach(item => {
    // 已上传完成：同步状态字段（保留本地上传任务中的 file/chunk 等）
    if (item.status === UploadStatus.Completed) {
      const index = tasks.value.findIndex(task => task.fileMd5 === item.fileMd5);
      if (index !== -1) {
        const target = tasks.value[index];
        // 本地活跃任务（带 File，正在校验/上传）：只更新后端回写字段，不改写 status，
        // 避免轮询/刷新竞态把"上传中"任务覆盖成"已完成"导致上传被跳过
        if (target.file) {
          target.parseStatus = item.parseStatus;
          target.errorMsg = item.errorMsg;
          target.chunkCount = item.chunkCount;
          target.tableChunks = item.tableChunks;
          target.totalPages = item.totalPages;
          target.orgTagName = item.orgTagName;
          target.createdAt = item.createdAt;
        } else {
          target.status = UploadStatus.Completed;
          target.parseStatus = item.parseStatus;
          target.errorMsg = item.errorMsg;
          target.chunkCount = item.chunkCount;
          target.tableChunks = item.tableChunks;
          target.totalPages = item.totalPages;
          target.orgTagName = item.orgTagName;
          target.isPublic = item.isPublic ?? target.isPublic;
          target.public = item.public ?? target.public;
          target.createdAt = item.createdAt;
        }
      } else {
        tasks.value.push(item);
      }
    } else if (!tasks.value.some(task => task.fileMd5 === item.fileMd5)) {
      // 未完成且本地无此任务（如刷新页面后）：标记中断，提示用户续传
      item.status = UploadStatus.Break;
      tasks.value.push(item);
    }
  });
}

/** 异步获取列表函数 该函数主要用于更新或初始化上传任务列表 它首先调用getData函数获取数据，然后根据获取到的数据状态更新任务列表 */
async function getList() {
  // 等待获取最新数据
  await getData();
  mergeTasks(data.value as unknown as Api.KnowledgeBase.UploadTask[]);
}

// #region 解析状态轮询（Kafka 异步链路：解析中→分块→向量化→已入库/失败）
const POLL_INTERVAL = 5000;
let pollTimer: ReturnType<typeof setInterval> | null = null;

/** 是否存在需要轮询的中间状态：上传未完成，或已上传但解析未到终态（success/failed） */
function hasIntermediateStatus() {
  return tasks.value.some(t => {
    if (t.status !== UploadStatus.Completed) return true;
    return t.parseStatus !== 'success' && t.parseStatus !== 'failed';
  });
}

/** 静默轮询：直接拉取 /documents/uploads 合并状态字段，不触发表格 loading */
async function pollTasks() {
  const { error, data: uploadList } = await fetchUploadList();
  if (!error) mergeTasks(uploadList.data ?? []);
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

/** 有中间状态则启动轮询（页面隐藏时暂停），全部终态则停止 */
function restartPolling() {
  stopPolling();
  if (!hasIntermediateStatus()) return;
  pollTimer = setInterval(async () => {
    if (document.hidden) return;
    await pollTasks();
    if (!hasIntermediateStatus()) stopPolling();
  }, POLL_INTERVAL);
}

onUnmounted(stopPolling);
// #endregion

async function handleDelete(fileMd5: string) {
  const index = tasks.value.findIndex(task => task.fileMd5 === fileMd5);

  // 本地无此任务（异常态）：直接调后端删除
  if (index === -1) {
    const { error } = await fetchDeleteDocument(fileMd5);
    if (!error) {
      window.$message?.success($t('common.deleteSuccess'));
      await getData();
      restartPolling();
    }
    return;
  }

  tasks.value[index].requestIds?.forEach(requestId => {
    request.cancelRequest(requestId);
  });

  // 如果文件一个分片也没有上传完成，则直接删除
  if (tasks.value[index].uploadedChunks && tasks.value[index].uploadedChunks.length === 0) {
    tasks.value.splice(index, 1);
    return;
  }

  const { error } = await fetchDeleteDocument(fileMd5);
  if (!error) {
    tasks.value.splice(index, 1);
    window.$message?.success($t('common.deleteSuccess'));
    await getData();
    restartPolling();
  }
}

// #region 文件上传
const uploadVisible = ref(false);
function handleUpload() {
  uploadVisible.value = true;
}

// 上传对话框关闭后刷新列表并启动轮询（新文件进入异步解析链路）
watch(uploadVisible, visible => {
  if (!visible) {
    getList().then(restartPolling);
  }
});
// #endregion

// #region 检索知识库
const searchVisible = ref(false);
function handleSearch() {
  searchVisible.value = true;
}
// #endregion

// 渲染上传状态（含 MD5 指纹校验阶段）
function renderStatus(row: Api.KnowledgeBase.UploadTask) {
  const { status, progress, fileMd5 } = row;
  if (status === UploadStatus.Completed) return <NTag type="success">{$t('kb.completed')}</NTag>;
  if (status === UploadStatus.Break) return <NTag type="error">{$t('kb.uploadInterrupted')}</NTag>;
  // 待上传且尚未生成文件指纹：校验中（展示指纹计算进度，避免"没反应"）
  if (status === UploadStatus.Pending && !fileMd5) {
    return (
      <div class="flex items-center gap-2">
        <span class="shrink-0 text-12px color-gray-500">{$t('kb.hashing')}</span>
        {progress > 0 ? <NProgress percentage={progress} processing class="w-80px" /> : <NSpin size="small" />}
      </div>
    );
  }
  return <NProgress percentage={progress} processing />;
}

/**
 * 渲染解析状态（01/02 回写字段 parseStatus，缺字段显示 "-" 不报错）
 *
 * pending 灰 / parsing 加载态 / success 绿 / failed 红 + errorMsg 的 NPopover
 */
function renderParseStatus(row: Api.KnowledgeBase.UploadTask) {
  const status = row.parseStatus;
  if (!status) return <span>-</span>;
  if (status === 'parsing')
    return (
      <NTag type="info">
        {/* 加载态：CSS 旋转圆环（unocss animate-spin） */}
        <span class="mr-1 inline-block h-12px w-12px animate-spin border-2 border-current border-t-transparent rounded-full" />
        {$t('kb.parseStatus.parsing')}
      </NTag>
    );
  if (status === 'success') return <NTag type="success">{$t('kb.parseStatus.success')}</NTag>;
  if (status === 'failed')
    return (
      <NPopover trigger="hover" placement="top">
        {{
          trigger: () => <NTag type="error">{$t('kb.parseStatus.failed')}</NTag>,
          default: () => (
            <div class="max-w-360px text-12px">
              <div class="font-bold">{$t('kb.parseError')}</div>
              <div>{row.errorMsg || '-'}</div>
            </div>
          )
        }}
      </NPopover>
    );
  // pending 灰
  return <NTag type="default">{$t('kb.parseStatus.pending')}</NTag>;
}

/** 渲染分块数（缺字段显示 "-"），hover tooltip 展示分块构成（表格块/总页数） */
function renderChunkCount(row: Api.KnowledgeBase.UploadTask) {
  return (
    <NPopover trigger="hover" placement="top">
      {{
        trigger: () => <span class="cursor-default">{row.chunkCount ?? '-'}</span>,
        default: () => (
          <div class="text-12px">
            {$t('kb.tableChunks')}: {row.tableChunks ?? '-'} / {$t('kb.totalPages')}: {row.totalPages ?? '-'}
          </div>
        )
      }}
    </NPopover>
  );
}

// #region 文件续传
function renderResumeUploadButton(row: Api.KnowledgeBase.UploadTask) {
  if (row.status === UploadStatus.Break) {
    if (row.file)
      return (
        <NButton type="primary" size="small" ghost onClick={() => resumeUpload(row)}>
          {$t('kb.resumeUpload')}
        </NButton>
      );
    return (
      <NUpload
        show-file-list={false}
        default-upload={false}
        accept={uploadAccept}
        onBeforeUpload={options => onBeforeUpload(options, row)}
        class="w-fit"
      >
        <NButton type="primary" size="small" ghost>
          {$t('kb.resumeUpload')}
        </NButton>
      </NUpload>
    );
  }
  return null;
}

// 任务列表存在文件，直接续传
function resumeUpload(row: Api.KnowledgeBase.UploadTask) {
  row.status = UploadStatus.Pending;
  store.startUpload();
}

async function onBeforeUpload(
  options: { file: UploadFileInfo; fileList: UploadFileInfo[] },
  row: Api.KnowledgeBase.UploadTask
) {
  const md5 = await calculateMD5(options.file.file!);
  if (md5 !== row.fileMd5) {
    window.$message?.error($t('kb.fileMismatch'));
    return false;
  }
  loading.value = true;
  const { error, data: progress } = await fetchUploadStatus(row.fileMd5);
  if (!error) {
    row.file = options.file.file!;
    row.status = UploadStatus.Pending;
    row.progress = progress.progress;
    row.uploadedChunks = progress.uploaded;
    store.startUpload();
    loading.value = false;
    return true;
  }
  loading.value = false;
  return false;
}
</script>

<template>
  <div class="min-h-500px flex-col-stretch gap-16px overflow-hidden lt-sm:overflow-auto">
    <NCard :title="$t('kb.fileListTitle')" :bordered="false" size="small" class="sm:flex-1-hidden card-wrapper">
      <template #header-extra>
        <TableHeaderOperation v-model:columns="columnChecks" :loading="loading" @add="handleUpload" @refresh="getList">
          <template #prefix>
            <NButton size="small" ghost type="primary" @click="handleSearch">
              <template #icon>
                <icon-ic-round-search class="text-icon" />
              </template>
              {{ $t('kb.searchKnowledgeBase') }}
            </NButton>
          </template>
        </TableHeaderOperation>
      </template>
      <NDataTable
        striped
        :columns="columns"
        :data="tasks"
        size="small"
        :flex-height="!appStore.isMobile"
        :scroll-x="1162"
        :loading="loading"
        remote
        :row-key="row => row.id"
        :pagination="false"
        class="sm:h-full"
      />
    </NCard>
    <UploadDialog v-model:visible="uploadVisible" />
    <SearchDialog v-model:visible="searchVisible" />

    <!-- 文件预览弹窗 -->
    <NModal
      v-model:show="previewVisible"
      preset="card"
      :title="$t('kb.filePreview')"
      class="w-80% max-w-1000px"
    >
      <FilePreview
        :file-name="previewFileName"
        :file-md5="previewFileMd5"
        :visible="previewVisible"
        @close="closeFilePreview"
      />
    </NModal>
  </div>
</template>

<style scoped lang="scss">
.file-list-container {
  transition: width 0.3s ease;
}

:deep() {
  .n-progress-icon.n-progress-icon--as-text {
    white-space: nowrap;
  }
}
</style>
