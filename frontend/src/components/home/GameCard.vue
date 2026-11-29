<template>
  <RouterLink :to="`/games/${game.id}`" class="card">
    <div class="thumbnail">
      <img v-if="game.capsule_url" :src="game.capsule_url" :alt="game.title" />
      <div v-else class="thumbnail-placeholder">
        <svg viewBox="0 0 80 80" xmlns="http://www.w3.org/2000/svg">
          <rect width="80" height="80" fill="#e8e2d5"/>
          <line x1="0" y1="0" x2="80" y2="80" stroke="#c8c2b4" stroke-width="1"/>
          <line x1="80" y1="0" x2="0" y2="80" stroke="#c8c2b4" stroke-width="1"/>
        </svg>
      </div>


      <!-- 위시리스트 버튼 (취향 분석 섹션에서만) -->
      <button v-if="showWishlist" class="wishlist-btn" @click.prevent="toggleWishlist">
        <svg xmlns="http://www.w3.org/2000/svg"
          :fill="isWishlisted ? '#c0392b' : 'none'"
          viewBox="0 0 24 24" stroke-width="1.5"
          :stroke="isWishlisted ? '#c0392b' : 'currentColor'">
          <path stroke-linecap="round" stroke-linejoin="round"
            d="M21 8.25c0-2.485-2.099-4.5-4.688-4.5-1.935 0-3.597 1.126-4.312 2.733-.715-1.607-2.377-2.733-4.313-2.733C5.1 3.75 3 5.765 3 8.25c0 7.22 9 12 9 12s9-4.78 9-12Z" />
        </svg>
      </button>
    </div>

    <div class="card-body">
      <h3 class="card-title">{{ game.title || '게임 제목' }}</h3>

      <!-- 취향 관련도 (취향 분석 섹션에서만) -->
      <div v-if="game.match != null" class="match-row">
        <div class="match-bar"><div class="match-fill" :style="{ width: game.match + '%' }"></div></div>
        <span class="match-label" title="검색 조건과 검증된 게임 설명의 일치 정도를 평가한 점수입니다. 확률이 아니며 같은 점수가 나올 수 있습니다.">관련도 {{ game.match }}점</span>
      </div>

      <!-- 추천 근거: AI 검색·찜과의 유사도 -->
      <div v-if="game.ai_sim != null || game.wish_sim != null" class="sim-row">
        <span v-if="game.ai_sim != null" class="sim-tag ai">AI 추천 {{ game.ai_sim }}% 유사</span>
        <span v-if="game.wish_sim != null" class="sim-tag wish">찜 {{ game.wish_sim }}% 유사</span>
      </div>

      <div v-if="showPrice" class="price-row">
        <span v-if="discountRate" class="price-original">
          {{ formatPrice(game.initial_price) }}
        </span>
        <span class="price-final">
          {{ formatPrice(game.final_price) }}
        </span>
      </div>

      <div class="tags">
        <span v-for="name in genreNames.slice(0, 3)" :key="name" class="tag">
          {{ name }}
        </span>
      </div>

      <!-- 정렬 기준별 강조 정보 -->
      <div v-if="sortMode" class="sort-info" :class="`sort-info--${sortMode}`">
        <!-- 최신순: 출시일 -->
        <template v-if="sortMode === 'recent'">
          <span class="si-date">{{ releaseDateFormatted || '출시일 미정' }}</span>
        </template>

        <!-- 할인순: 할인율 + 현재가 -->
        <template v-else-if="sortMode === 'discount'">
          <template v-if="discountRate">
            <span class="si-disc-rate">-{{ discountRate }}%</span>
            <span class="si-disc-price">{{ formatPrice(game.final_price) }}</span>
          </template>
          <span v-else class="si-empty">할인 없음</span>
        </template>

        <!-- 평점순: 별점 -->
        <template v-else-if="sortMode === 'rating'">
          <template v-if="game.metacritic_score">
            <span class="si-star">★</span>
            <span class="si-score">{{ game.metacritic_score }}</span>
          </template>
          <span v-else class="si-empty">평점 없음</span>
        </template>

        <!-- 가격순: 가격 표시 -->
        <template v-else-if="sortMode === 'price'">
          <span v-if="discountRate" class="si-price-orig">{{ formatPrice(game.initial_price) }}</span>
          <span class="si-price-final">{{ formatPrice(game.final_price) }}</span>
        </template>
      </div>
    </div>
  </RouterLink>
</template>

<script setup>
import { ref, computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { wishlistAPI } from '@/api/services'
import { useAuthStore } from '@/stores/auth'
import { useNotificationStore } from '@/stores/notifications'

const props = defineProps({
  game: {
    type: Object,
    default: () => ({})
  },
  showPrice: {
    type: Boolean,
    default: false
  },
  showWishlist: {
    type: Boolean,
    default: false
  },
  sortMode: {
    type: String,
    default: null   // 'recent' | 'discount' | 'rating' | 'price'
  }
})

const router = useRouter()
const authStore = useAuthStore()
const notificationStore = useNotificationStore()
const isWishlisted = ref(props.game.is_wishlisted || false)

const discountRate = computed(() => {
  const init = props.game.initial_price
  const final = props.game.final_price
  if (init && final && Number(init) > Number(final)) {
    return Math.round((1 - Number(final) / Number(init)) * 100)
  }
  return null
})

const genreNames = computed(() => (props.game.genres || []).map(g => g.name))

const releaseDateFormatted = computed(() => {
  const raw = props.game.release_date
  if (!raw) return null
  const d = new Date(raw)
  if (isNaN(d)) return raw
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}.${m}.${day}`
})

async function toggleWishlist() {
  if (!authStore.isLoggedIn) {
    router.push('/login')
    return
  }
  const prev = isWishlisted.value
  isWishlisted.value = !prev
  try {
    if (!prev) {
      await wishlistAPI.add(props.game.id)
      notificationStore.refresh()
    } else {
      await wishlistAPI.remove(props.game.id)
    }
  } catch {
    isWishlisted.value = prev
  }
}

function formatPrice(price) {
  if (price === null || price === undefined) return '추후 업데이트 예정'
  if (Number(price) === 0) return '무료'
  return '₩' + Number(price).toLocaleString('ko-KR')
}
</script>

<style scoped>
.card {
  display: block;
  width: 100%;
  text-decoration: none;
  color: inherit;
  background: #FFFDF7;
  border: 1px solid #D8C4A3;
  border-radius: 12px;
  overflow: hidden;
  transition: transform 0.15s, box-shadow 0.15s;
  font-family: 'Pretendard', sans-serif;
}
.card:hover {
  transform: translateY(-3px);
  box-shadow: 0 8px 24px rgba(58, 36, 16, 0.12);
}

.thumbnail {
  position: relative;
  aspect-ratio: 4/3;
  overflow: hidden;
  background: #FFF0D6;
}
.thumbnail img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.thumbnail-placeholder {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
.thumbnail-placeholder svg {
  width: 100%;
  height: 100%;
}

.badge-discount {
  position: absolute;
  top: 8px;
  left: 8px;
  background: #D97706;
  color: white;
  font-size: 11px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 999px;
}

.wishlist-btn {
  position: absolute;
  top: 8px;
  right: 8px;
  background: rgba(255,255,255,0.9);
  border: none;
  border-radius: 50%;
  padding: 6px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s;
}
.wishlist-btn:hover {
  background: white;
}
.wishlist-btn svg {
  width: 18px;
  height: 18px;
  color: #6B5A45;
}

.card-body {
  padding: 12px 14px 14px;
}

.card-title {
  font-size: 14px;
  font-weight: 600;
  color: #2F2418;
  margin: 0 0 6px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: 'Pretendard', sans-serif;
}

.price-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}
.price-original {
  font-size: 12px;
  color: #6B5A45;
  text-decoration: line-through;
}
.price-final {
  font-size: 14px;
  font-weight: 700;
  color: #3A2410;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}
.tag {
  font-size: 11px;
  color: #6B5A45;
  background: #FFF0D6;
  border-radius: 999px;
  padding: 2px 8px;
}

/* ── 정렬 기준 정보 ── */
.sort-info {
  display: flex;
  align-items: center;
  gap: 5px;
  margin: 25px 0 0;
  min-height: 22px;
}

/* 최신순: 출시일 */
.sort-info--recent .si-date {
  display: inline-block;
  background: #F0EBE0;
  color: #6B5A45;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
  letter-spacing: 0.02em;
}

/* 할인순 */
.sort-info--discount .si-disc-rate {
  background: #D97706;
  color: #fff;
  font-size: 9px;
  font-weight: 800;
  padding: 3px 8px;
  border-radius: 999px;
  letter-spacing: 0.02em;
}
.sort-info--discount .si-disc-price {
  font-size: 13px;
  font-weight: 700;
  color: #3A2410;
}

/* 평점순 */
.sort-info--rating {
  gap: 3px;
}
.sort-info--rating .si-star {
  color: #D97706;
  font-size: 13px;
  display: inline-flex;
  align-items: center;
  line-height: 1;
}
.sort-info--rating .si-score {
  font-size: 14px;
  font-weight: 800;
  color: #2F2418;
}

/* 가격순 */
.sort-info--price .si-price-orig {
  font-size: 11px;
  color: #9E9585;
  text-decoration: line-through;
}
.sort-info--price .si-price-final {
  font-size: 13px;
  font-weight: 700;
  color: #1e3a5f;
}

/* 공통 빈값 */
.si-empty {
  font-size: 11px;
  color: #C2B8A8;
}

/* 취향 관련도 지표 */
.match-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 6px 0 8px;
}
.match-bar {
  flex: 1;
  height: 6px;
  background: #ece6da;
  border-radius: 999px;
  overflow: hidden;
}
.match-fill {
  height: 100%;
  background: linear-gradient(90deg, #f0a85a, #c96012);
  border-radius: 999px;
}
.match-label {
  font-size: 11px;
  font-weight: 700;
  color: #c96012;
  flex-shrink: 0;
}

/* 추천 근거: AI·찜 유사도 태그 */
.sim-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin: 0 0 8px;
}
.sim-tag {
  font-size: 10px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
}
.sim-tag.ai { color: #c96012; background: #fdf0e0; }
.sim-tag.wish { color: #c0392b; background: #fbe9e7; }
</style>
