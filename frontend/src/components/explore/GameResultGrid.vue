<template>
  <section class="result">
    <!-- 헤더 -->
    <div class="row">
      <div class="left">
        <h3 class="title">{{ sectionTitle }}</h3>
        <span class="sub">{{ subtitle }}</span>
      </div>
      <div class="right">
        <template v-if="type === 'search'">
          <span class="sort-label">정렬 :</span>
          <select :value="sort" @change="$emit('update:sort', $event.target.value)" class="sort-select">
            <option value="recent">최신순</option>
            <option value="discount">할인순</option>
            <option value="rating">평점순</option>
            <option value="price">가격순</option>
          </select>
        </template>
      </div>
    </div>

    <!-- 제출 전 안내 -->
    <EmptyState
      v-if="!submitted && !loading && !restoreLoading"
      :icon="type === 'ai' ? 'sparkle' : 'search'"
      :message="type === 'ai'
        ? '원하는 게임을 위에서 설명하고 <strong>추천받기</strong> 버튼을 눌러보세요.'
        : '키워드나 필터로 게임을 검색해보세요.'"
    />
    <div v-else-if="restoreLoading" class="dots-state">
      <span class="dot"></span><span class="dot"></span><span class="dot"></span>
    </div>
    <div v-else-if="loading" class="grid">
      <div v-for="i in 6" :key="i" class="skeleton-card">
        <div class="sk-thumb"></div>
        <div class="sk-line w70"></div>
        <div class="sk-line w50"></div>
        <div class="sk-line w30"></div>
      </div>
    </div>
    <p v-else-if="errorMessage" role="alert">{{ errorMessage }}</p>
    <EmptyState
      v-else-if="games.length === 0"
      icon="search"
      message="<strong>검색하신 목록이 없습니다.</strong><br />다른 키워드나 필터로 변경해보세요!"
      :show-reset="true"
      @reset="$emit('reset')"
    />

    <!-- 5. 결과 그리드 (AI/검색 공통) + 페이지네이션 -->
    <template v-else>
      <div class="grid">
        <GameCard v-for="g in games" :key="g.id" :game="g" :sort-mode="type === 'search' ? sort : null" />
      </div>
      <Pagination
        v-if="totalPages > 1"
        :current-page="currentPage"
        :total-pages="totalPages"
        @change="$emit('page-change', $event)"
      />
    </template>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import GameCard from '../home/GameCard.vue'
import EmptyState from './EmptyState.vue'
import Pagination from '../common/Pagination.vue'

const props = defineProps({
  type:           { type: String,  default: 'ai' },
  errorMessage:   { type: String, default: '' },
  games:          { type: Array,   default: () => [] },     // 현재 페이지 항목
  loading:        { type: Boolean, default: false },
  restoreLoading: { type: Boolean, default: false },  // 히스토리 복원 전용
  submitted:      { type: Boolean, default: false },
  sort:           { type: String,  default: 'recent' },
  currentPage:    { type: Number,  default: 1 },
  totalPages:     { type: Number,  default: 1 },
  totalCount:     { type: Number,  default: 0 },     // 전체 결과 수(검색)
})
defineEmits(['reset', 'update:sort', 'page-change'])


const sectionTitle = computed(() => props.type === 'ai' ? '추천 결과' : '검색 결과')
const subtitle = computed(() => {
  if (props.restoreLoading || props.loading) return ''
  if (props.type === 'ai') return 'AI 추천 결과입니다.'
  return `총 ${props.totalCount}개의 게임`
})
</script>

<style scoped>
.result { margin-bottom: 48px; }

.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.left { display: flex; align-items: baseline; gap: 10px; }
.title { font-size: 18px; font-weight: 800; color: #1a1510; }
.sub { font-size: 13px; color: #9e9585; min-height: 18px; }
.right { display: flex; align-items: center; gap: 4px; }
.more-link { font-size: 13px; font-weight: 600; color: #1e3a5f; text-decoration: none; }
.more-link:hover { opacity: 0.7; }

.sort-label {
  font-size: 13px;
  font-weight: 600;
  color: #6b6050;
  white-space: nowrap;
}
.sort-select {
  padding: 6px 12px 6px 8px;
  border: 1px solid #e8e4d9;
  border-radius: 8px;
  font-size: 13px;
  color: #3d3529;
  background: #fff;
  outline: none;
  cursor: pointer;
  font-family: inherit;
}

/* ── 점 세 개 로딩 ── */
.dots-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 56px 0;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #1e3a5f;
  opacity: 0;
  animation: dot-pop 1.2s ease-in-out infinite;
}
.dot:nth-child(1) { animation-delay: 0s; }
.dot:nth-child(2) { animation-delay: 0.2s; }
.dot:nth-child(3) { animation-delay: 0.4s; }

@keyframes dot-pop {
  0%, 80%, 100% { opacity: 0;   transform: scale(0.6); }
  40%           { opacity: 1;   transform: scale(1); }
}

/* 그리드 (AI/검색 공통: 한 줄 5개) */
.grid {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 14px;
}

@media (max-width: 960px) {
  .grid {
    grid-template-columns: repeat(3, 1fr);
  }
}

/* 스켈레톤 */
.skeleton-card { background: #fff; border-radius: 12px; overflow: hidden; border: 1px solid #e8e4d9; }
.sk-thumb {
  aspect-ratio: 4/3;
  background: linear-gradient(90deg, #f0ece3 25%, #e8e2d5 50%, #f0ece3 75%);
  background-size: 200% 100%;
  animation: shimmer 1.4s infinite;
}
.sk-line {
  height: 11px;
  margin: 10px 12px 0;
  background: linear-gradient(90deg, #f0ece3 25%, #e8e2d5 50%, #f0ece3 75%);
  background-size: 200% 100%;
  animation: shimmer 1.4s infinite;
  border-radius: 999px;
}
.sk-line:last-child { margin-bottom: 12px; }
.w70 { width: 70%; }
.w50 { width: 50%; }
.w30 { width: 30%; }
@keyframes shimmer {
  0%   { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}
</style>