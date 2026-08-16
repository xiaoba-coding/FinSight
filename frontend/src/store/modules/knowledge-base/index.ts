import { nanoid } from '~/packages/utils/src';
import { fetchMergeFile, fetchUploadChunk } from '@/service/api';

export const useKnowledgeBaseStore = defineStore(SetupStoreId.KnowledgeBase, () => {
  const tasks = ref<Api.KnowledgeBase.UploadTask[]>([]);
  const activeUploads = ref<Set<string>>(new Set());

  async function uploadChunk(task: Api.KnowledgeBase.UploadTask): Promise<boolean> {
    const totalChunks = Math.ceil(task.totalSize / chunkSize);

    const chunkStart = task.chunkIndex * chunkSize;
    const chunkEnd = Math.min(chunkStart + chunkSize, task.totalSize);
    const chunk = task.file.slice(chunkStart, chunkEnd);

    task.chunk = chunk;
    const requestId = nanoid();
    task.requestIds ??= [];
    task.requestIds.push(requestId);
    console.log(`[upload] uploadChunk: ${task.fileName}, idx=${task.chunkIndex}/${totalChunks}, chunkBytes=${chunk?.size}`);
    const { error, data } = await fetchUploadChunk({
      requestId,
      data: {
        file: task.chunk,
        fileMd5: task.fileMd5,
        chunkIndex: task.chunkIndex,
        totalSize: task.totalSize,
        fileName: task.fileName,
        orgTag: task.orgTag,
        isPublic: task.isPublic ?? false
      }
    });
    console.log(`[upload] uploadChunk resp: idx=${task.chunkIndex}, error=${!!error}, uploaded=${data?.uploaded?.length}`);

    task.requestIds = task.requestIds.filter(id => id !== requestId);

    if (error) return false;

    // 更新任务状态（任务可能被页面刷新/合并逻辑移除，找不到则跳过状态更新）
    const updatedTask = tasks.value.find(t => t.fileMd5 === task.fileMd5);
    if (updatedTask) {
      updatedTask.uploadedChunks = data.uploaded;
      updatedTask.progress = Number.parseFloat(data.progress.toFixed(2));
    }

    if (data.uploaded.length === totalChunks) {
      const success = await mergeFile(task);
      if (!success) return false;
    }
    return true;
  }

  async function mergeFile(task: Api.KnowledgeBase.UploadTask) {
    try {
      const { error } = await fetchMergeFile({ fileMd5: task.fileMd5, fileName: task.fileName });
      if (error) return false;

      // 更新任务状态为已完成（任务可能被移除，找不到则静默）
      const index = tasks.value.findIndex(t => t.fileMd5 === task.fileMd5);
      if (index !== -1) tasks.value[index].status = UploadStatus.Completed;
      return true;
    } catch {
      return false;
    }
  }

  /**
   * 异步函数：将上传请求加入队列
   *
   * 流程：先创建任务并立即加入列表（显示"校验中"）→ 计算 MD5（大文件耗时，进度回写任务）→
   * 重复检查 → 启动上传。任务在 MD5 计算期间即显示进度反馈，避免"点了没反应"。
   */
  async function enqueueUpload(form: Api.KnowledgeBase.Form) {
    // 获取文件列表中的第一个文件
    const file = form.fileList![0].file!;
    console.log(
      `[upload] enqueueUpload: ${file?.name}, size=${file?.size}, type=${typeof file}, existingTasks=${tasks.value.length}`
    );

    // 幂等：同名+同大小的任务已存在 → 复用旧任务（重置为待上传），
    // 避免重复点击/双提交入口创建多个同文件任务，互相移除导致全部丢失
    const existing = tasks.value.find(t => t.fileName === file.name && t.totalSize === file.size);
    if (existing) {
      if (existing.status === UploadStatus.Uploading) {
        console.log(`[upload] same file uploading, skip: ${file.name}`);
        window.$message?.error('文件正在上传中');
        return;
      }
      console.log(`[upload] reuse existing task: ${file.name}, prevStatus=${existing.status}`);
      existing.file = file; // 用户重新选择的 File 对象
      existing.status = UploadStatus.Pending;
      existing.uploadedChunks = [];
      existing.progress = 0;
      existing.errorMsg = undefined;
      try {
        await startUpload();
      } catch (e) {
        console.error('[upload] startUpload error (reuse):', e);
      }
      return;
    }

    // 创建新的上传任务对象（fileMd5 待 MD5 计算后回填；taskId 唯一标识，判重不依赖对象引用）
    const newTask: Api.KnowledgeBase.UploadTask = {
      taskId: nanoid(),
      file,
      chunk: null,
      chunkIndex: 0,
      fileMd5: '',
      fileName: file.name,
      totalSize: file.size,
      public: form.isPublic,
      isPublic: form.isPublic,
      uploadedChunks: [],
      progress: 0,
      status: UploadStatus.Pending,
      orgTag: form.orgTag
    };
    newTask.orgTagName = form.orgTagName ?? null;

    // 将新的上传任务添加到任务队列中（先显示，MD5 计算后再启动上传）
    tasks.value.push(newTask);
    console.log(
      `[upload] after push: tasks=${JSON.stringify(tasks.value.map(t => ({ n: t.fileName, md5: (t.fileMd5 || '').slice(0, 8), id: (t.taskId || '').slice(0, 6) })))}`
    );

    // 防重复（MD5 前，按名+大小）：只拦截"真正在上传中（Uploading）"的本地任务。
    // Pending 卡死/中断/后端残留（无 file 或非 Uploading）一律放行，交由 MD5 判重阶段替换/重传。
    const dupByName = tasks.value.find(
      t =>
        t.taskId !== newTask.taskId &&
        !!t.file &&
        t.status === UploadStatus.Uploading &&
        t.fileName === file.name &&
        t.totalSize === file.size
    );
    if (dupByName) {
      console.log(`[upload] duplicate by name+size blocked: ${file.name}`);
      tasks.value = tasks.value.filter(t => t.taskId !== newTask.taskId);
      window.$message?.error('文件正在上传中');
      return;
    }

    // 计算文件的MD5值（分片计算，进度回写任务 progress；大文件可能耗时数秒~数十秒）
    let md5: string;
    try {
      md5 = await calculateMD5(file, pct => {
        // 用 taskId 定位（Vue 响应式代理会破坏对象引用比较，不能 x === newTask）
        const t = tasks.value.find(x => x.taskId === newTask.taskId);
        if (t) {
          t.progress = Math.round(pct * 100);
          t.status = UploadStatus.Pending; // 校验中（progress>0 时表格显示校验进度）
        }
      });
    } catch (e) {
      console.error('计算文件MD5失败:', e);
      window.$message?.error('文件读取失败');
      tasks.value = tasks.value.filter(t => t.taskId !== newTask.taskId);
      return;
    }
    newTask.fileMd5 = md5;
    newTask.progress = 0;
    console.log(`[upload] MD5 assigned: ${newTask.fileName} = ${md5.slice(0, 8)}...`);

    // 检查是否已存在相同文件（MD5 确定后）——只拦截"真正活跃"的任务，其余放行/自愈
    const existingTask = tasks.value.find(
      t => t.taskId !== newTask.taskId && t.fileMd5 === md5
    );
    if (existingTask) {
      if (!existingTask.file) {
        // 后端残留记录（无 File，无法续传）：移除后放行重传（后端幂等覆盖）
        console.log(`[upload] remove backend record, re-upload allowed: ${existingTask.fileName}`);
        tasks.value = tasks.value.filter(t => t.taskId !== existingTask.taskId);
      } else if (existingTask.status === UploadStatus.Uploading) {
        // 真正在上传中：拦截本次重复提交
        tasks.value = tasks.value.filter(t => t.taskId !== newTask.taskId);
        console.log(`[upload] uploading, blocked: ${existingTask.fileName}`);
        window.$message?.error('文件正在上传中');
        return;
      } else if (existingTask.status === UploadStatus.Completed) {
        // 本地已完成：拦截（提示已存在；如需覆盖请先删除）
        tasks.value = tasks.value.filter(t => t.taskId !== newTask.taskId);
        console.log(`[upload] file exists (completed), blocked: ${existingTask.fileName}`);
        window.$message?.error('文件已存在');
        return;
      } else {
        // Pending（可能卡住）或 Break（中断）：用新任务替换旧任务，正常重传
        console.log(`[upload] replace stale task: ${existingTask.fileName}, status=${existingTask.status}`);
        tasks.value = tasks.value.filter(t => t.taskId !== existingTask.taskId);
      }
    }
    console.log(
      `[upload] after dedupe, newTask in tasks: ${tasks.value.some(t => t.taskId === newTask.taskId)}, tasks=${tasks.value.map(t => t.fileName).join(',')}`
    );

    // 启动上传流程（await + catch：捕获 startUpload 内部任何异常并打印，避免静默卡死）
    console.log(`[upload] calling startUpload: ${newTask.fileName}`);
    try {
      await startUpload();
    } catch (e) {
      console.error('[upload] startUpload error:', e);
    }
  }

  /** 启动文件上传的异步函数 该函数负责从待上传队列中启动文件上传任务，并管理并发上传的数量 */
  async function startUpload() {
    // 看门狗：清理状态错乱的任务（Uploading 但不在 activeUploads = 上次异常残留，重置为 Pending 重新入队）
    const stale = tasks.value.filter(
      t => t.status === UploadStatus.Uploading && !activeUploads.value.has(t.fileMd5)
    );
    if (stale.length) {
      console.log(`[upload] watchdog recover stale uploading: ${stale.map(t => t.fileName).join(',')}`);
      stale.forEach(t => {
        t.status = UploadStatus.Pending;
      });
    }

    // 限制可同时上传的文件个数
    if (activeUploads.value.size >= 3) {
      console.log(`[upload] startUpload skip: activeUploads=${activeUploads.value.size} >= 3`);
      return;
    }
    // 获取待上传的文件
    const pendingTasks = tasks.value.filter(
      t => t.status === UploadStatus.Pending && !activeUploads.value.has(t.fileMd5)
    );
    console.log(
      `[upload] startUpload inspect: tasks=${tasks.value.length}, pending=${pendingTasks.length}, ` +
        `statuses=${JSON.stringify(tasks.value.map(t => ({ n: t.fileName, s: t.status, md5: (t.fileMd5 || '').slice(0, 8), hasFile: !!t.file })))}`
    );

    // 如果没有待上传的文件，则直接返回
    if (pendingTasks.length === 0) {
      console.log('[upload] startUpload skip: no pending tasks');
      return;
    }

    // 获取第一个待上传的文件
    const task = pendingTasks[0];

    try {
      // 状态置位与上传循环同处 try：任何异常都会释放 activeUploads 并置 Break，避免卡死
      task.status = UploadStatus.Uploading;
      activeUploads.value.add(task.fileMd5);

      // 计算文件总片数
      const totalChunks = Math.ceil(task.totalSize / chunkSize);
      console.log(`[upload] startUpload: ${task.fileName}, totalChunks=${totalChunks}, chunkSize=${chunkSize}`);

      if (task.uploadedChunks.length === totalChunks) {
        const success = await mergeFile(task);
        if (!success) throw new Error('文件合并失败');
      }
      // const promises = [];
      // 遍历所有片数
      for (let i = 0; i < totalChunks; i += 1) {
        // 如果未上传，则上传
        if (!task.uploadedChunks.includes(i)) {
          task.chunkIndex = i;
          // promises.push(uploadChunk(task))
          // eslint-disable-next-line no-await-in-loop
          const success = await uploadChunk(task);
          if (!success) throw new Error('分片上传失败');
        }
      }
      // await Promise.all(promises)
    } catch (e) {
      console.error('%c [ 👉 upload error 👈 ]-168', 'font-size:16px; background:#94cc97; color:#d8ffdb;', e);
      // 如果上传失败，则将任务状态设置为中断（任务可能被移除，找不到则静默）
      const index = tasks.value.findIndex(t => t.fileMd5 === task.fileMd5);
      if (index !== -1) tasks.value[index].status = UploadStatus.Break;
    } finally {
      // 无论成功或失败，都从活跃队列中移除（避免 activeUploads 泄漏卡死后续上传）
      activeUploads.value.delete(task.fileMd5);
      // 继续下一个任务
      startUpload();
    }
  }

  return {
    tasks,
    activeUploads,
    enqueueUpload,
    startUpload
  };
});
