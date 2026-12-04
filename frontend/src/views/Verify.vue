<template>
  <div>
    <div class="page-head">
      <div>
        <h1>对读脊</h1>
        <p>投影文案与水位读实测同屏对读；回执后深度必须能被解释。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <div class="panel" v-if="data">
      <p><strong>投影</strong></p>
      <p class="mono">{{ data.projection?.projection }}</p>
      <p style="margin-top: 1rem"><strong>水位实测</strong></p>
      <p class="mono">
        深度={{ data.watermark.depth }} / 上限={{ data.watermark.buffer_cap }} · 软={{
          data.watermark.soft_water
        }}
        · 硬={{ data.watermark.hard_water }} · 背压={{ data.watermark.backpressure }}
        · 回执口径={{ data.watermark.ack_depth_mode }} · 在缓回执={{ data.watermark.acked_in_buffer }}
        · 当前端={{ data.watermark.current_device_name }}（{{ data.watermark.current_device_depth }}）
      </p>
      <p style="margin-top: 1rem"><strong>分端深度</strong></p>
      <p class="mono" v-for="d in data.watermark.devices" :key="d.device_id">
        {{ d.device_name }} = {{ d.depth }}
      </p>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const data = ref(null);
async function load() {
  data.value = await api.get("/对读脊");
}
onMounted(load);
</script>
