"""Reject plausible attendance guesses; preserve genuine toddler and preschool programmes."""
import unittest
import os
from dataclasses import replace
from unittest.mock import Mock, patch

from src.blocklist import event_blocked
from src.child_filter import _validate_decision, classify_event
from src.family import load_family_preferences
from test_event_updates import PARADE, NOW


REJECTED = [
    ('XXXVII Memoriał Marka Petrusewicza w Orbicie', 'xxxvii-memorial-marka-petrusewicza',
     'International swimming competition. Spectators can watch the races and use a photobooth.'),
    ('WROCŁAWSKI MIĘDZYSZKOLNY TURNIEJ SZACHOWY GAMBIT SÓWECZKI', 'wroclawski-miedzyszkolny-turniej-szachowy-gambit-soweczki',
     'Turniej szachowy dla klas 0-IV. Zgłoszenia przez szkoły.'),
    ('Targi Unikatów Anime', 'targi-unikatow-anime-wroclaw',
     'Market stalls with anime illustrations, crafts and merchandise. Free admission.'),
    ('Koncert Mantr - Ma Sangeeta Anand & Andrzej Kędzierski', 'koncert-mantr-ma-sangeeta-anand-andrzej-kedzierski',
     'Koncert mantr, wspólne śpiewanie i słuchanie. Bilety 80 zł.'),
    ('Festiwal Ślubnych Marzeń | 5 edycja!', 'festiwal-slubnych-marzen-5-edycja',
     'Wedding vendors, food tastings, photobooth and live painting.'),
    ('Pretorian Golden Series + GALA PRETORIAN TEAM', 'pretorian-golden-series-gala-pretorian-team',
     'Zawody dla roczników 2016-2019. Judo-Ball dla roczników 2020-2021.'),
]


def data_for(quote, activity=None, age=60, kind='explicit_age', **updates):
    data = dict(is_cinema_screening=False, suitable_ages_months=[age], locality='Wrocław',
        location_evidence='Wrocław', confidence=0.95, reason='Programme matches requested age',
        event_description='An organised activity for young children.', participation_access='open_family_activity',
        child_evidence=[dict(age_months=age, evidence_type=kind, source_quote=quote, activity_quote=activity or quote)])
    data.update(updates)
    return data


def validate(data, text):
    return _validate_decision(data, replace(PARADE, title='Test event', venue='Wrocław'), text, load_family_preferences())


class ChildProgrammeTests(unittest.TestCase):
    def test_feedback_series_blocked_by_title_and_url_in_other_sources(self):
        for title, slug, _ in REJECTED:
            for ev in [replace(PARADE, title=title, url='https://another-source.example/999'),
                       replace(PARADE, title='Wydarzenie', url='https://another-source.example/' + slug + '-987')]:
                with self.subTest(title=title, url=ev.url):
                    self.assertTrue(event_blocked(ev, NOW))

    def test_all_six_attendance_guesses_fail_without_age_programme_evidence(self):
        for title, _, text in REJECTED:
            data = data_for(text, child_evidence=[], reason='A five-year-old could watch, browse or join in')
            with self.subTest(title=title):
                self.assertFalse(validate(data, text).relevant)

    def test_source_quotes_must_exist_not_be_invented(self):
        data = data_for('Warsztaty dla dzieci 3-6 lat.')
        self.assertFalse(validate(data, 'Adult wedding fair with a photobooth.').relevant)

    def test_family_wording_is_not_age_evidence(self):
        quote = 'Rodzinne zajęcia dla wszystkich.'
        self.assertFalse(validate(data_for(quote), quote).relevant)

    def test_school_classes_not_converted_to_preschool_ages(self):
        quote = 'Zajęcia dla klas 0-IV.'
        self.assertFalse(validate(data_for(quote), quote).relevant)

    def test_school_kindergarten_venue_does_not_prove_preschool_programme(self):
        quote = 'Zespół Szkolno-Przedszkolny nr 25'
        activity = 'Zajęcia szachowe.'
        self.assertFalse(validate(data_for(quote, activity, kind='preschool_program'), quote + ' ' + activity).relevant)

    def test_birth_year_category_does_not_prove_open_family_activity(self):
        quote = 'Zabawy Judo-Ball dla roczników 2020-2021.'
        self.assertFalse(validate(data_for(quote), quote).relevant)

    def test_restricted_access_rejects_even_a_matching_age_category(self):
        quote = 'Zajęcia dla dzieci 5-6 lat.'
        for access in ['restricted_school_or_competition', 'adult_or_trade_event', 'general_spectator', 'unknown']:
            with self.subTest(access=access):
                self.assertFalse(validate(data_for(quote, participation_access=access), quote).relevant)

    def test_preschool_workshop_accepts_five_year_old(self):
        quote = 'Warsztaty dla dzieci 3-6 lat.'
        decision = validate(data_for(quote), quote)
        self.assertTrue(decision.relevant)
        self.assertEqual(decision.suitable_ages_months, (60,))
        self.assertEqual(decision.child_evidence[0]['source_quote'], quote)

    def test_preschool_storytime_without_numeric_age(self):
        quote = 'Czytanie bajek dla przedszkolaków.'
        self.assertTrue(validate(data_for(quote, kind='preschool_program'), quote).relevant)

    def test_toddler_programme_without_numeric_age(self):
        quote = 'Zabawy sensoryczne dla maluchów.'
        self.assertTrue(validate(data_for(quote, age=20, kind='toddler_program'), quote).relevant)
        self.assertFalse(validate(data_for(quote, age=60, kind='toddler_program'), quote).relevant)

    def test_targeted_childrens_theatre_is_allowed_even_with_seated_audience(self):
        quote = 'Spektakl dla dzieci 3-6 lat.'
        self.assertTrue(validate(data_for(quote), quote).relevant)

    def test_low_confidence_withheld_even_with_plausible_evidence(self):
        quote = 'Warsztaty dla dzieci 3-6 lat.'
        self.assertFalse(validate(data_for(quote, confidence=0.7), quote).relevant)

    def test_only_child_with_supported_evidence_survives(self):
        quote = 'Warsztaty dla dzieci 3-6 lat.'
        decision = validate(data_for(quote, suitable_ages_months=[20, 60]), quote)
        self.assertEqual(decision.suitable_ages_months, (60,))

    def test_stitched_or_paraphrased_activity_quote_is_not_verbatim(self):
        quote = 'Warsztaty dla dzieci 3-6 lat.'
        text = quote + ' Dzieci malują. Rodzice pomagają.'
        self.assertFalse(validate(data_for(quote, 'Dzieci malują... Rodzice pomagają.'), text).relevant)

    def test_explicit_title_alone_does_not_bypass_missing_classifier(self):
        ev = replace(PARADE, title='Warsztaty dla dzieci 3-6 lat', venue='Wrocław')
        with patch.dict(os.environ, {}, clear=True), \
             patch('src.child_filter.get_child_classification', return_value=None), \
             patch('src.child_filter._fetch_event_context', return_value=ev.title):
            self.assertFalse(classify_event(None, Mock(), ev, 'new-event').relevant)


if __name__ == '__main__':
    unittest.main()
