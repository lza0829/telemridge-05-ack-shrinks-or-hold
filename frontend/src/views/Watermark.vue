<template>
  <div>
    <div class="page-head">
      <div>
        <h1>水位读</h1>
        <p>当前缓冲深度相对软硬水位；分端深度与回执口径同屏。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <div class="hero-strip" v-if="w">
      <div class="stat"><b>{{ w.depth }}</b><span>当前深度</span></div>
      <div class="stat"><b>{{ w.soft_water }}</b><span>软水位</span></div>
      <div class="stat"><b>{{ w.hard_water }}</b><span>硬水位</span></div>
      <div class="stat"><b>{{ w.buffer_cap }}</b><span>缓冲上限</span></div>
    </div>
    <div class="panel" v-if="w">
      <p>
        软水位：
        <span class="tag" :class="w.over_soft ? 'warn' : 'ok'">{{ w.over_soft ? "已过" : "未过" }}</span>
        硬水位：
        <span class="tag" :class="w.over_hard ? 'bad' : 'ok'">{{ w.over_hard ? "已过" : "未过" }}</span>
        · 回执深度口径：<span class="tag">{{ w.ack_depth_mode }}</span>
        · 当前端：<strong>{{ w.current_device_name }}</strong>（本端深度 {{ w.current_device_depth }}）
      </p>
      <table>
        <thead>
          <tr><th>端</th><th>深度</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="d in w.devices" :key="d.device_id">
            <td>{{ d.device_name }}</td>
            <td class="mono">{{ d.depth }}</td>
            <td>
              <span v-if="d.device_id === w.current_device_id" class="tag ok">当前端</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const w = ref(null);
async function load() {
  w.value = await api.get("/水位读");
}
onMounted(load);
</script>
