import unittest
from types import SimpleNamespace

from recommendations.subject_matching import extract_subject_evidence


def game(title, description='', description_ko=''):
    return SimpleNamespace(
        game_id=1,
        title=title,
        title_ko='',
        description=description,
        description_ko=description_ko,
    )


class TitleReferenceTests(unittest.TestCase):
    def test_short_title_is_not_animal_evidence(self):
        item = game(
            'Sleeping Dogs: Definitive Edition',
            'Sleeping Dogs is an action game about undercover police work.',
        )

        result = extract_subject_evidence(item, 'dog')

        self.assertFalse(result['description_match'])

    def test_subtitle_is_not_animal_evidence(self):
        item = game(
            'Kane & Lynch 2: Dog Days',
            'Dog Days is the continuation of Kane & Lynch.',
        )

        result = extract_subject_evidence(item, 'dog')

        self.assertFalse(result['description_match'])

    def test_missing_colon_is_handled(self):
        item = game(
            'Watch Dogs: Legion',
            'In Watch Dogs Legion, you build a resistance.',
        )

        result = extract_subject_evidence(item, 'dog')

        self.assertFalse(result['description_match'])

    def test_korean_particle_is_handled(self):
        item = game(
            'Watch Dogs: Legion',
            description_ko='Watch Dogs Legion에서는 저항군을 구축합니다.',
        )

        result = extract_subject_evidence(item, 'dog')

        self.assertFalse(result['description_match'])

    def test_real_dog_sentence_is_preserved(self):
        item = game(
            'Watch Dogs: Legion',
            (
                'Watch Dogs Legion is an action game. '
                'A cute dog follows the player.'
            ),
        )

        result = extract_subject_evidence(item, 'dog')

        self.assertTrue(result['description_match'])
        self.assertEqual(
            result['description_evidence'][0]['sentence'],
            'A cute dog follows the player.',
        )

    def test_real_dog_in_same_sentence_is_preserved(self):
        item = game(
            'Watch Dogs: Legion',
            'In Watch Dogs Legion, a cute dog follows the player.',
        )

        result = extract_subject_evidence(item, 'dog')

        self.assertTrue(result['description_match'])


if __name__ == '__main__':
    unittest.main()