import unittest
from types import SimpleNamespace

from recommendations.subject_matching import (
    collect_game_evidence,
    extract_subject_evidence,
    find_subject_terms,
)


def make_game(title='', description='', title_ko='', description_ko=''):
    return SimpleNamespace(
        game_id=1,
        title=title,
        title_ko=title_ko,
        description=description,
        description_ko=description_ko,
    )


class SubjectMatchingTests(unittest.TestCase):
    def test_english_substrings_are_excluded(self):
        for text in ('Dogma', 'underdog', 'Beamdog'):
            with self.subTest(text=text):
                self.assertEqual(find_subject_terms(text, 'dog'), [])

    def test_company_name_is_not_evidence(self):
        game = make_game(
            title='Adventure Example',
            description='An adventure developed by Naughty Dog.',
        )

        result = extract_subject_evidence(game, 'dog')

        self.assertFalse(result['description_match'])

    def test_title_repetition_is_not_description_evidence(self):
        game = make_game(
            title='Watch Dogs',
            description='Watch Dogs is an open-world action game.',
        )

        result = extract_subject_evidence(game, 'dog')

        self.assertTrue(result['title_match'])
        self.assertFalse(result['description_match'])
        self.assertEqual(result['semantic_status'], 'not_checked')

    def test_company_name_does_not_hide_real_dog_sentence(self):
        game = make_game(
            title='Adventure Example',
            description=(
                'Developed by Naughty Dog. '
                'You can adopt a puppy and care for it.'
            ),
        )

        result = extract_subject_evidence(game, 'dog')

        self.assertTrue(result['description_match'])
        self.assertIn(
            'adopt a puppy',
            result['description_evidence'][0]['sentence'],
        )

    def test_korean_particles_are_supported(self):
        self.assertTrue(find_subject_terms('개가 따라옵니다.', 'dog'))
        self.assertTrue(find_subject_terms('강아지들을 돌봅니다.', 'dog'))
        self.assertTrue(find_subject_terms('반려견과 여행합니다.', 'dog'))

    def test_korean_counts_and_other_words_are_excluded(self):
        for text in (
            '새로운 기능을 개발했습니다.',
            '10개의 미션이 있습니다.',
            '두 개의 상자를 엽니다.',
            '10 개의 지도를 탐험합니다.',
        ):
            with self.subTest(text=text):
                self.assertEqual(find_subject_terms(text, 'dog'), [])

    def test_negative_sentence_is_preserved_for_semantic_check(self):
        game = make_game(
            description_ko='이 게임에는 강아지가 등장하지 않습니다.',
        )

        result = extract_subject_evidence(game, 'dog')

        self.assertTrue(result['description_match'])
        self.assertIn(
            '등장하지 않습니다',
            result['description_evidence'][0]['sentence'],
        )
        self.assertEqual(result['semantic_status'], 'not_checked')

    def test_title_and_description_are_separate(self):
        game = make_game(
            title='Happy Puppies',
            description='Care for cute puppies in your own shelter.',
        )

        result = extract_subject_evidence(game, 'dog')

        self.assertTrue(result['title_match'])
        self.assertTrue(result['description_match'])

    def test_qualifiers_are_preserved(self):
        game = make_game(
            description_ko='귀여운 강아지를 돌보는 게임입니다.',
        )

        intent = {
            'required_subjects': [{
                'subject': 'dog',
                'qualifiers': ['귀여운'],
                'source_quote': '귀여운 개가 나오는',
            }],
            'excluded_subjects': [],
        }

        result = collect_game_evidence(game, intent)
        requirement = result['required_subjects'][0]

        self.assertEqual(requirement['qualifiers'], ['귀여운'])
        self.assertTrue(requirement['description_match'])


if __name__ == '__main__':
    unittest.main()