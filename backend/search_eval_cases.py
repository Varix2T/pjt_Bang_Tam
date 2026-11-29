"""현재 DB를 기준으로 작성한 검색 평가 사례.

expected: 상위 결과에 포함되기를 기대하는 대표 게임.
forbidden: 이 검색에서 추천되면 안 되는 대표 게임.
expected_mode:
    all: 대표 기대 게임을 모두 찾아야 한다.
    any: 대표 기대 게임 중 하나 이상을 찾으면 된다.

이 목록은 모든 정답 게임을 망라하지 않는다.
목록에 없는 결과는 사람이 설명 근거를 검토해야 한다.
"""

CASESET_VERSION = "2026-11-26-v4"

GAME_TITLES = {
    3: "Portal 2",
    6: "Portal",
    48: "Stardew Valley",
    80: "Sid Meier's Civilization V",
    135: "Portal Knights",
    160: "Euro Truck Simulator 2",
    197: "Sid Meier’s Civilization VI",
    211: "Papers, Please",
    221: "Subnautica",
    287: "Celeste",
    290: "Frostpunk",
    304: "Overcooked",
    332: "It Takes Two",
    375: "Slay the Spire",
    404: "Outer Wilds",
    468: "Overcooked! 2",
    604: "Factorio",
    754: "Return Of The Obra Dinn",
    792: "Satisfactory",
    842: "Gunpoint",
    996: "Baba Is You",
    1020: "Defy Gravity Extended",
}


def case(
    number,
    query,
    expected,
    forbidden,
    basis,
    *,
    expected_mode="all",
    constraints=None,
):
    return {
        "number": number,
        "query": query,
        "expected": expected,
        "forbidden": forbidden,
        "expected_mode": expected_mode,
        "constraints": constraints or {},
        "basis": basis,
    }


CASES = [
    case(
        1,
        "농사를 짓고 마을 주민과 관계를 쌓는 게임",
        [48],
        [604],
        "Stardew Valley 설명에 작물 재배, 가축 사육, 주민 교류와 결혼이 있다.",
    ),
    case(
        2,
        "공장을 만들고 자원 생산을 자동화하는 게임",
        [792, 604],
        [48],
        "Satisfactory는 공장 자동화, Factorio는 채굴·가공 설비를 설명한다.",
    ),
    case(
        3,
        "컨베이어 벨트와 기차로 공장 물류를 연결하는 게임",
        [792],
        [160],
        "Satisfactory 설명에 컨베이어와 자동 운전 트럭·기차가 있다.",
    ),
    case(
        4,
        "친구와 온라인으로 함께 요리하는 게임",
        [468],
        [304, 3],
        "Overcooked! 2는 온라인 플레이, 1편은 온라인 미지원이 명시되어 있다.",
    ),
    case(
        5,
        "같은 화면에서 친구와 협동으로 요리하는 게임",
        [304, 468],
        [332],
        "Overcooked 두 작품은 로컬 협동 요리를 설명한다.",
    ),
    case(
        6,
        "둘이 협동해서 공간 이동 포털 퍼즐을 푸는 게임",
        [3],
        [6, 135],
        "Portal 2는 포털 퍼즐과 2인 협동을 설명한다. Portal은 협동 불가다.",
    ),
    case(
        7,
        "혼자 할 수 있는 공간 이동 포털 퍼즐 게임",
        [6, 3],
        [135],
        "Portal 두 작품은 포털 퍼즐이며 DB상 싱글플레이를 지원한다.",
        constraints={"is_singleplayer": True},
    ),
    case(
        8,
        "카드를 조합해 덱을 만들고 매번 다른 경로에 도전하는 싱글 게임",
        [375],
        [197],
        "Slay the Spire 설명에 덱 구성, 달라지는 경로, 싱글플레이가 있다.",
        constraints={"is_singleplayer": True},
    ),
    case(
        9,
        "역사 속 문명을 이끌며 도시·기술·외교를 발전시키는 게임",
        [197, 80],
        [290],
        "Civilization 설명에 역사 문명, 도시, 연구와 외교가 있다.",
    ),
    case(
        10,
        "혹한에서 도시를 운영하고 시민 생존을 위해 법과 자원을 관리하는 게임",
        [290],
        [197],
        "Frostpunk 설명에 혹한, 도시 생존, 자원 관리와 법률이 있다.",
    ),
    case(
        11,
        "유럽에서 트럭을 직접 운전해 화물을 배달하는 게임",
        [160],
        [792],
        "Euro Truck Simulator 2는 유럽에서 운전자가 화물을 배송하는 게임이다.",
    ),
    case(
        12,
        "반복되는 시간 속에서 우주를 탐험하고 미스터리를 푸는 게임",
        [404],
        [221],
        "Outer Wilds 설명에 태양계 탐험과 끝없는 시간 반복이 있다.",
    ),
    case(
        13,
        "바닷속을 탐험하면서 산소와 식량을 관리하는 생존 게임",
        [221],
        [404],
        "Subnautica 설명에 심해 탐험, 산소 보충, 음식과 물 관리가 있다.",
    ),
    case(
        14,
        "블록을 움직여 게임 규칙 자체를 바꾸는 퍼즐 게임",
        [996],
        [6, 842, 1020],
        "Baba Is You는 규칙 블록을 움직여 동작과 목표를 바꾼다고 설명한다.",
    ),
    case(
        15,
        "공중 대시와 벽 타기로 어려운 구간을 반복 도전하는 플랫폼 게임",
        [287],
        [996],
        "Celeste 설명에 공중 대시, 등반, 어려운 레벨과 빠른 재시작이 있다.",
    ),
    case(
        16,
        "입국 심사관이 되어 서류를 검사하고 입국 여부를 판단하는 게임",
        [211],
        [754],
        "Papers, Please는 입국 서류 검사다. Obra Dinn의 전작 언급은 근거가 아니다.",
    ),
    case(
        17,
        "배에서 벌어진 미스터리를 조사하는 게임",
        [754],
        [211],
        "Obra Dinn 설명에 돌아온 실종 상선, 선원 명부와 보험 조사가 있다.",
    ),
    case(
        18,
        "혼자 플레이할 수 있는 게임으로만 추천해줘. 협동 전용은 제외해줘",
        [287, 375, 6],
        [332],
        "기대 게임은 싱글 지원, It Takes Two는 DB상 싱글 미지원이다.",
        expected_mode="constraints",
        constraints={"is_singleplayer": True},
    ),
    case(
        19,
        "1만 원 이하이고 온라인으로 친구와 요리할 수 있는 게임",
        [468],
        [304, 332],
        "작성 당시 Overcooked! 2는 6500원이며 온라인 요리를 지원한다.",
        constraints={"price_max": 10000},
    ),
    case(
        20,
        "농사와 주민 교류가 핵심이고, 협동도 되면 좋겠어",
        [48],
        [468, 604],
        "농사·주민 교류가 필수이고 협동은 선호다. Stardew는 모두 충족한다.",
    ),
]

# Core mechanics versus theme versus quality: examples supplement the diverse baseline.
GAME_TITLES.update({167: 'AudioSurf', 552: 'Crypt of the NecroDancer', 947: 'Beat Saber'})
CASES.extend([
    case(21, '박자에 맞춰 조작하는 리듬 게임', [167, 552, 947], [1, 2, 635, 559],
         '각 설명에 rhythm game 또는 박자에 맞춘 플레이 근거. 전투의 비유적 리듬은 제외.'),
    case(22, '음악이 핵심 플레이인 게임', [167, 552, 947], [1, 2, 635, 559],
         '음악과 입력 또는 트랙 생성이 연결된 게임. OST 존재나 명성만으로는 핵심 플레이가 아니다.'),
    case(23, '음악이 좋은 게임', [1, 2, 48, 167, 552, 947, 981], [],
         '기존 Great Soundtrack 계열 태그의 긍정 평가. 특정 음악 장르일 필요 없음.', expected_mode='any'),
])

GAME_TITLES.update({1: 'Grand Theft Auto V', 2: 'The Witcher 3: Wild Hunt',
                   635: 'Kane & Lynch 2: Dog Days', 559: 'Superhot: Mind Control Delete',
                   981: 'Figment'})

# Regression exclusions discovered by reviewing actual returned evidence.
for _case in CASES:
    if _case['number'] in (1, 20):
        _case['forbidden'] = sorted(set(_case['forbidden']) | {140, 280, 625})
    if _case['number'] == 9:
        _case['forbidden'] = sorted(set(_case['forbidden']) | {382, 624})
    if _case['number'] == 21:
        _case['forbidden'] = sorted(set(_case['forbidden']) | {169})
GAME_TITLES.update({140: 'Turnip Boy Commits Tax Evasion', 280: 'Surviving Mars',
                   625: 'Tropico 3', 382: 'Stellaris', 624: 'Endless Legend',
                   169: 'Superbrothers: Sword & Sworcery'})
CASESET_VERSION = '2026-11-26-v5'

# Broad quality requests have many valid answers, just like single-player requests.
# Check independently stored tags or manually reviewed explicit positive descriptions.
for _case in CASES:
    if _case['number'] == 23:
        _case['expected_mode'] = 'constraints'
        _case['constraints'] = {'mood_name': '음악이 좋은', 'reviewed_description_evidence': {
            '1188': {'field': 'description', 'quote': 'Masterfully crafted soundtrack: A high-octane original score by acclaimed electronic music artist Nibana, featuring the reveal of his brand new music project and collaborations with Psychedelic Trance legends like Ajja and Lunarave.'},
            '988': {'field': 'description', 'quote': 'However, considering the astonishing soundtrack and overall setting of the game, the difficulties can be set aside, as the game will allow the players to immerse in the journey truly.'},
        }}
CASESET_VERSION = '2026-11-26-v7'
