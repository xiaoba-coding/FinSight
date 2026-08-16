<script setup lang="ts">
import { enableStatusOptions } from '@/constants/common';
import { $t } from '@/locales';

defineOptions({
  name: 'UserSearch'
});

const emit = defineEmits<{
  search: [];
}>();

const { formRef } = useNaiveForm();

const model = defineModel<Api.User.SearchParams>('model', { required: true });

watchEffect(() => {
  search();
});
async function search() {
  emit('search');
}
</script>

<template>
  <NCard :bordered="false" size="small" class="rd-full px-6">
    <NForm ref="formRef" :model="model" label-placement="left" :show-feedback="false" inline>
      <NFormItem :label="$t('admin.keyword')" path="keyword">
        <NInput v-model:value="model.keyword" :placeholder="$t('admin.keywordPlaceholder')" clearable />
      </NFormItem>
      <NFormItem :label="$t('admin.orgTag')" path="userGender">
        <OrgTagCascader v-model:value="model.orgTag" clearable class="w-200px!" />
      </NFormItem>
      <NFormItem :label="$t('admin.enabledStatus')" path="status">
        <NSelect
          v-model:value="model.status"
          :placeholder="$t('admin.enabledStatusPlaceholder')"
          :options="enableStatusOptions"
          clearable
          class="w-200px!"
        />
      </NFormItem>
    </NForm>
  </NCard>
</template>

<style scoped></style>
