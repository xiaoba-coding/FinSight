import SparkMD5 from 'spark-md5';
import { $t } from '@/locales';

/**
 * Transform record to option
 *
 * @example
 *   ```ts
 *   const record = {
 *     key1: 'label1',
 *     key2: 'label2'
 *   };
 *   const options = transformRecordToOption(record);
 *   // [
 *   //   { value: 'key1', label: 'label1' },
 *   //   { value: 'key2', label: 'label2' }
 *   // ]
 *   ```;
 *
 * @param record
 */
export function transformRecordToOption<T extends Record<string, string>>(record: T) {
  return Object.entries(record).map(([value, label]) => ({
    value,
    label
  })) as CommonType.Option<keyof T, T[keyof T]>[];
}

/**
 * Translate options
 *
 * @param options
 */
export function translateOptions(options: CommonType.Option<string, App.I18n.I18nKey>[]) {
  return options.map(option => ({
    ...option,
    label: $t(option.label)
  }));
}

/**
 * Toggle html class
 *
 * @param className
 */
export function toggleHtmlClass(className: string) {
  function add() {
    document.documentElement.classList.add(className);
  }

  function remove() {
    document.documentElement.classList.remove(className);
  }

  return {
    add,
    remove
  };
}

// 文件大小转换，根据文件大小转换为K、M、G
export function fileSize(size: number) {
  if (size < 1024 * 1024) {
    return `${(size / 1024).toFixed(2)}K`;
  }
  if (size < 1024 * 1024 * 1024) {
    return `${(size / 1024 / 1024).toFixed(2)}M`;
  }
  return `${(size / 1024 / 1024 / 1024).toFixed(2)}G`;
}

/**
 * 计算文件 MD5（SparkMD5 增量分片，基于 Blob.arrayBuffer 异步读取）
 *
 * 说明：早期实现用 FileReader.onload 回调，存在回调不触发导致 Promise 永不 settle
 * （上传任务永久卡在"校验中"）的问题；现改为原生 Blob.arrayBuffer() + await，
 * 读取失败会正常 reject 并向上抛错。
 *
 * @param file        目标文件
 * @param onProgress  分片进度回调（0-1，每片完成触发；大文件计算耗时期间供 UI 展示进度）
 */
export async function calculateMD5(file: File, onProgress?: (percent: number) => void): Promise<string> {
  // 超时保护：任何环境异常（文件读取挂起/浏览器问题）都明确报错，避免任务永久卡在"校验中"
  const timeoutMs = 60000;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error('文件指纹计算超时')), timeoutMs);
  });

  const compute = async (): Promise<string> => {
    // 分片自适应：至少 10MB，最大 64 片（超大文件自动加大分片，避免读取次数过多）
    const chunkSize = Math.max(10 * 1024 * 1024, Math.ceil(file.size / 64));
    const totalChunks = Math.ceil(file.size / chunkSize);
    const spark = new SparkMD5.ArrayBuffer();

    console.log(`[upload] MD5 start: ${file.name}, size=${file.size}, chunks=${totalChunks}`);

    for (let i = 0; i < totalChunks; i += 1) {
      const start = i * chunkSize;
      const end = Math.min(start + chunkSize, file.size);
      // 原生异步读取（读取失败会 reject 并向上抛错）
      const buffer = await file.slice(start, end).arrayBuffer();
      spark.append(buffer);
      if (onProgress) {
        onProgress((i + 1) / totalChunks);
      }
      // 每片让出一帧主线程：大文件长时间计算时不冻结 UI，进度条持续推进
      await new Promise(resolve => setTimeout(resolve, 0));
    }

    const md5 = spark.end();
    console.log(`[upload] MD5 done: ${md5}`);
    return md5;
  };

  try {
    return await Promise.race([compute(), timeout]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

export function formatDate(date: string | number | null | undefined, format = 'YYYY-MM-DD HH:mm:ss') {
  if (!date) return '';
  return dayjs(date).format(format);
}

// 获取文件扩展名
export function getFileExt(fileName: string) {
  if (!fileName) return '';
  return fileName.split('.').pop();
}
