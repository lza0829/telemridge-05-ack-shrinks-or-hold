<template>
  <div>
    <div class="page-head">
      <div>
        <h1>回执核</h1>
        <p>登记在缓回执；深度按当前口径收口，登记前后要能对读。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>

    <div class="hero-strip" v-if="water">
      <div class="stat"><b>{{ water.depth }}</b><span>当前深度</span></div>
      <div class="stat"><b>{{ water.ack_depth_mode }}</b><span>回执深度口径</span></div>
      <div class="stat"><b>{{ water.hard_water }}</b><span>硬水位</span></div>
    </div>

    <div class="panel">
      <p class="msg">
        口径说明：立刻释放——回执后该序离缓（态变已发），深度下降并让出名额；
        占位保留——回执只记回执态，行仍在缓，深度不降，名额须另行释放。
      </p>
      <div class="row">
        <label>端编号<input v-model.number="form.device_id" type="number" min="1" /></label>
        <label>序<input v-model.number="form.seq" type="number" min="1" /></label>
        <label>云端引用<input v-model="form.cloud_ref" /></label>
        <label
          >本次口径
          <select v-model="form.mode">
            <option :value="null">按策略页（{{ water?.ack_depth_mode || "立刻释放" }}）</option>
            <option>立刻释放</option>
            <option>占位保留</option>
          </select>
        </label>
        <button @click="ack">登记回执</button>
        <button class="secondary" @click="release">释放占位</button>
      </div>
      <p class="msg" :class="{ err }">{{ msg }}</p>
    </div>

    <div class="panel">
      <p><strong>半截回执（回执半）</strong></p>
      <div class="row">
        <label>端编号<input v-model.number="half.device_id" type="number" min="1" /></label>
        <label>序<input v-model.number="half.seq" type="number" min="1" /></label>
        <label>云端引用<input v-model="half.cloud_ref" /></label>
        <button class="secondary" @click="halfAck(false)">掐住（未确认）</button>
        <button @click="halfAck(true)">收口确认</button>
      </div>
      <p class="msg">未确认时深度与回执都留在进行中，不得写已回执。</p>
      <table>
        <thead>
          <tr><th>编号</th><th>端</th><th>序</th><th>云端引用</th><th>态</th><th>时间</th></tr>
        </thead>
        <tbody>
          <tr v-for="h in halves" :key="h.id">
            <td>{{ h.id }}</td>
            <td>{{ h.device_name }}</td>
            <td>{{ h.seq }}</td>
            <td>{{ h.cloud_ref }}</td>
            <td><span class="tag" :class="h.status === '进行中' ? 'warn' : 'ok'">{{ h.status }}</span></td>
            <td class="mono">{{ h.at }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="panel">
      <table>
        <thead>
          <tr>
            <th>端</th>
            <th>序</th>
            <th>云端引用</th>
            <th>来源</th>
            <th>口径</th>
            <th>深度前→后</th>
            <th>时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in rows" :key="a.id">
            <td>{{ a.device_name }}</td>
            <td>{{ a.seq }}</td>
            <td>{{ a.cloud_ref }}</td>
            <td><span class="tag" :class="a.source === '补传' ? 'warn' : ''">{{ a.source }}</span></td>
            <td>{{ a.mode }}</td>
            <td class="mono">{{ a.depth_before }} → {{ a.depth_after }}</td>
            <td class="mono">{{ a.at }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api";
const rows = ref([]);
const halves = ref([]);
const water = ref(null);
const form = reactive({ device_id: 1, seq: 1, cloud_ref: "云回", mode: null });
const half = reactive({ device_id: 1, seq: 1, cloud_ref: "云半" });
const msg = ref("");
const err = ref(false);

async function load() {
  rows.value = await api.get("/回执核");
  halves.value = await api.get("/回执半");
  water.value = await api.get("/水位读");
}
async function ack() {
  err.value = false;
  try {
    const r = await api.post("/回执核", {
      device_id: form.device_id,
      seq: form.seq,
      cloud_ref: form.cloud_ref,
      mode: form.mode,
    });
    msg.value = `回执登记：${r.mode}，深度 ${r.depth_before} → ${r.depth_after}，该序 ${r.status}`;
    await load();
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
async function release() {
  err.value = false;
  try {
    const r = await api.post("/回执核/释放", { device_id: form.device_id, seq: form.seq });
    msg.value = `已释放占位：深度 ${r.depth_before} → ${r.depth_after}`;
    await load();
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
async function halfAck(confirm) {
  err.value = false;
  try {
    const r = await api.post("/回执半", { ...half, confirm });
    msg.value = confirm ? `已收口，深度 ${r.depth_before} → ${r.depth_after}` : "已掐住，回执未确认，深度不变";
    await load();
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
onMounted(load);
</script>
