<script setup lang="ts">
import { uploadAccept } from '@/constants/common';
import { $t } from '@/locales';

defineOptions({
  name: 'UploadDialog'
});

const loading = ref(false);
const visible = defineModel<boolean>('visible', { default: false });

const authStore = useAuthStore();

const { formRef, validate, restoreValidation } = useNaiveForm();
const { defaultRequiredRule } = useFormRules();

const model = ref<Api.KnowledgeBase.Form>(createDefaultModel());

function createDefaultModel(): Api.KnowledgeBase.Form {
  return {
    orgTag: null,
    orgTagName: '',
    isPublic: false,
    fileList: []
  };
}

const rules = ref<FormRules>({
  orgTag: defaultRequiredRule,
  isPublic: defaultRequiredRule,
  // 空文件列表必须拦截（type:'array' 才能把空数组判为空值）
  fileList: [{ required: true, type: 'array', message: $t('form.required') }]
});

function close() {
  visible.value = false;
}

const store = useKnowledgeBaseStore();
let submitting = false;
async function handleSubmit() {
  // 防重入：NModal @positive-click 与 #action 保存按钮可能同时触发 handleSubmit，
  // 重复调用会创建两个相同文件的任务，导致第二个被"文件正在上传中"拦截
  if (submitting) return;
  submitting = true;
  try {
    await validate();
    // 先关闭弹窗，上传（含 MD5 计算）在后台进行，任务立即出现在列表
    close();
    await store.enqueueUpload(model.value);
  } catch (err) {
    console.error('上传提交失败:', err);
    // 校验失败或入队异常：给出明确提示，避免"点了没反应"
    window.$message?.error($t('kb.uploadSubmitFailed'));
  } finally {
    submitting = false;
  }
}

watch(visible, () => {
  if (visible.value) {
    model.value = createDefaultModel();
    restoreValidation();
  }
});

function onUpdate(option: unknown) {
  if (option) model.value.orgTagName = (option as Api.OrgTag.Item).name;
}
</script>

<template>
  <NModal
    v-model:show="visible"
    preset="dialog"
    :title="$t('kb.uploadTitle')"
    :show-icon="false"
    :mask-closable="false"
    class="w-500px!"
    @positive-click="handleSubmit"
  >
    <NForm ref="formRef" :model="model" :rules="rules" label-placement="left" :label-width="100" mt-10>
      <NFormItem v-if="authStore.isAdmin" :label="$t('kb.orgTag')" path="orgTag">
        <OrgTagCascader v-model:value="model.orgTag" @change="onUpdate" />
      </NFormItem>
      <NFormItem v-else :label="$t('kb.orgTag')" path="orgTag">
        <TheSelect
          v-model:value="model.orgTag"
          url="/users/org-tags"
          key-field="orgTagDetails"
          label-field="name"
          value-field="tagId"
          @change="onUpdate"
        />
      </NFormItem>

      <NFormItem :label="$t('kb.isPublic')" path="isPublic">
        <NRadioGroup v-model:value="model.isPublic" name="radiogroup">
          <NSpace :size="16">
            <NRadio :value="true">{{ $t('kb.public') }}</NRadio>
            <NRadio :value="false">{{ $t('kb.private') }}</NRadio>
          </NSpace>
        </NRadioGroup>
      </NFormItem>
      <NFormItem :label="$t('kb.fileDesc')" path="fileList">
        <NUpload
          v-model:file-list="model.fileList"
          :accept="uploadAccept"
          :max="1"
          :multiple="false"
          :default-upload="false"
        >
          <NButton>{{ $t('kb.uploadFile') }}</NButton>
        </NUpload>
      </NFormItem>
    </NForm>
    <template #action>
      <NSpace :size="16">
        <NButton @click="close">{{ $t('common.cancel') }}</NButton>
        <NButton type="primary" @click="handleSubmit">{{ $t('kb.save') }}</NButton>
      </NSpace>
    </template>
  </NModal>
</template>

<style scoped></style>
