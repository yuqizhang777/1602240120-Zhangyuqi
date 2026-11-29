<script setup lang="ts">
import {money, dateText, label, quantity} from './api';

defineProps<{items:any[], columns:any[], busy?:boolean}>();
defineEmits(['open']);

const isNumeric = (key:string) => key.endsWith('_cents') || key.endsWith('_milli') || ['minutes', 'area', 'current_version', 'version'].includes(key);
const isStatus = (key:string) => ['status', 'allergy_status', 'active', 'enabled'].includes(key);

function statusClass(row:any, key:string) {
  return ['active', 'enabled'].includes(key) ? (row[key] ? 'active' : 'inactive') : row[key];
}

function format(row:any, key:string) {
  const value = row[key];
  if (key.endsWith('_cents')) return money(value);
  if (key.endsWith('_milli')) return quantity(value);
  if (['at', 'starts', 'ends', 'arrived_at', 'happened_at'].includes(key)) return dateText(value);
  if (['active', 'enabled'].includes(key)) return value ? '启用' : '停用';
  if (Array.isArray(value)) return value.join(' / ');
  return ['status', 'allergy_status', 'kind', 'mode'].includes(key) ? label(value) : value ?? '—';
}
</script>

<template>
  <div class="record-table" :aria-busy="!!busy">
    <div v-if="busy && items.length" class="table-progress" role="status" aria-label="正在更新记录"></div>
    <div class="table-scroll">
      <table class="data-table" role="table">
        <thead role="rowgroup">
          <tr role="row">
            <th v-for="column in columns" :key="column[0]" scope="col" role="columnheader" :class="{'numeric-cell': isNumeric(column[0])}">{{column[1]}}</th>
            <th class="actions-column" scope="col" role="columnheader">操作</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          <tr v-for="row in items" :key="row.id" class="data-record-row" role="row">
            <td v-for="(column, index) in columns" :key="column[0]" role="cell" :data-label="column[1]" :class="{'numeric-cell': isNumeric(column[0]), 'primary-cell': index === 0, 'status-cell': isStatus(column[0])}">
              <span v-if="isStatus(column[0])" class="badge" :class="statusClass(row, column[0])">{{format(row, column[0])}}</span>
              <strong v-else-if="index === 0">{{format(row, column[0])}}</strong>
              <span v-else>{{format(row, column[0])}}</span>
            </td>
            <td class="row-actions" role="cell" data-label="操作">
              <div class="record-actions">
                <slot name="actions" :row="row">
                  <button class="text-btn" @click="$emit('open', row)">查看</button>
                </slot>
              </div>
            </td>
          </tr>
          <tr v-if="!items.length" class="empty-row" role="row">
            <td :colspan="columns.length + 1" class="empty-cell" role="cell">
              <div class="table-empty" role="status" aria-live="polite">
                <span class="empty-symbol" :class="{'is-loading': busy}" aria-hidden="true">
                  <svg v-if="busy" viewBox="0 0 32 32" fill="none"><circle cx="16" cy="16" r="11" stroke="currentColor" stroke-width="2" opacity=".2"/><path d="M16 5a11 11 0 0 1 11 11" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
                  <svg v-else viewBox="0 0 32 32" fill="none"><rect x="7" y="5" width="18" height="23" rx="3" stroke="currentColor" stroke-width="1.6"/><path d="M12 12h8M12 17h8M12 22h4M12 3v4M20 3v4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
                </span>
                <strong>{{busy ? '正在读取记录' : '暂时没有相关记录'}}</strong>
                <p>{{busy ? '请稍候，最新数据即将呈现。' : '当前范围内没有可显示的记录。'}}</p>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.record-table{position:relative;min-width:0}
.table-scroll{border:1px solid #e4eaf0;border-radius:12px;isolation:isolate}
.data-table{font-size:13px}
.data-table th{padding:14px 17px;color:#667b91;font-size:11px;font-weight:600;letter-spacing:.2px;border-top:0;background:#f3f7fa}
.data-table td{padding:17px;color:#455d74;border-bottom-color:#edf1f5}
.data-table .data-record-row{display:table-row;padding:0;border:0}
.data-table .data-record-row:last-child td{border-bottom:0}
.data-table .primary-cell strong{font-size:13px;font-weight:600;color:#213d56}
.data-table .numeric-cell{text-align:right;font-variant-numeric:tabular-nums;letter-spacing:.1px}
.data-table td.numeric-cell{font-weight:600;color:#294b68}
.data-table .actions-column,.data-table .row-actions{position:sticky;right:0;z-index:1;min-width:88px;text-align:right;box-shadow:-1px 0 0 #e8eef3}
.data-table .actions-column{background:#f3f7fa}
.data-table .row-actions{background:#fff;max-width:none;overflow:visible}
.data-table .data-record-row:hover td{background:#f6f9fc}
.record-actions{display:flex;align-items:center;justify-content:flex-end;gap:13px}
.record-actions :deep(.text-btn){font-size:12px;font-weight:600;min-height:30px}
.data-table .badge{font-size:11px;padding:4px 9px;border-radius:6px;font-weight:500;gap:5px}
.data-table .badge::before{content:'';height:5px;width:5px;flex-shrink:0;border-radius:50%;background:currentColor;opacity:.7}
.data-table .badge.inactive{background:#eff1f3;color:#728191}
.data-table .empty-cell{padding:0;max-width:none;text-align:center;border:0}
.table-empty{display:flex;align-items:center;flex-direction:column;padding:40px 20px;min-height:210px;justify-content:center;white-space:normal}
.empty-symbol{display:grid;place-items:center;width:54px;height:54px;margin-bottom:14px;border-radius:17px;background:#edf3f8;color:#7b96ad}
.empty-symbol svg{width:30px;height:30px}
.table-empty>strong{color:#4a637a;font-size:14px;font-weight:600}
.table-empty>p{margin:7px 0 0;font-size:12px;line-height:1.6;color:#8594a3}
.is-loading svg{animation:record-spin 1s linear infinite}
.table-progress{position:absolute;z-index:3;left:12px;right:12px;top:0;height:2px;overflow:hidden;background:#e4edf4}
.table-progress::after{content:'';display:block;width:35%;height:100%;background:#6a8ca9;animation:record-progress 1.5s ease-in-out infinite}
@keyframes record-spin{to{transform:rotate(360deg)}}
@keyframes record-progress{from{transform:translateX(-100%)}to{transform:translateX(390%)}}
@media(max-width:759px){
  .table-scroll{border:0;overflow:visible;border-radius:0}
  .data-table,.data-table tbody{display:block;width:100%;white-space:normal}
  .data-table thead{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
  .data-table .data-record-row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:16px;row-gap:16px;padding:17px;margin:0 0 14px;border:1px solid #e1e8ef;border-radius:12px;background:#fff;box-shadow:0 3px 12px #203b5610}
  .data-table .data-record-row:last-child{margin-bottom:0}
  .data-table .data-record-row>td{display:flex;flex-direction:column;align-items:flex-start;gap:6px;min-width:0;max-width:none;padding:0;border:0;font-size:13px;text-align:left;overflow:visible;white-space:normal;overflow-wrap:anywhere;background:transparent}
  .data-table .data-record-row>td::before{content:attr(data-label);font-size:11px;font-weight:400;letter-spacing:0;color:#7c8e9e}
  .data-table .data-record-row>td.primary-cell{grid-column:1/-1;padding-bottom:14px;border-bottom:1px solid #edf1f5}
  .data-table .primary-cell strong{font-size:15px;line-height:1.65}
  .data-table .data-record-row>td.numeric-cell{font-size:15px;font-weight:600}
  .data-table .data-record-row>td.row-actions{position:static;grid-column:1/-1;display:block;padding-top:12px;border-top:1px solid #edf1f5;box-shadow:none}
  .data-table .row-actions::before{display:none}
  .record-actions{justify-content:flex-end;flex-wrap:wrap;gap:8px}
  .record-actions :deep(.text-btn){display:inline-flex;align-items:center;justify-content:center;min-height:42px;min-width:58px;padding:8px 13px;border:1px solid #dce6ee;border-radius:7px;background:#f7fafc;font-size:12px}
  .record-actions :deep(.text-btn:hover){background:#eaf2f8;text-decoration:none}
  .data-table .empty-row,.data-table .empty-cell{display:block}
  .table-empty{border:1px dashed #dce5ed;border-radius:12px;background:#fbfcfe;padding:30px 17px}
  .table-progress{top:-5px;left:0;right:0}
}
@media(prefers-reduced-motion:reduce){.is-loading svg,.table-progress::after{animation:none}}
@media print{
  .table-scroll{overflow:visible;border-radius:0}
  .data-table .actions-column,.data-table .row-actions{display:none}
  .data-table{font-size:10px}
  .table-progress{display:none}
}
</style>
