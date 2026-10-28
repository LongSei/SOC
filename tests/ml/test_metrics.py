import numpy as np
import pytest

from ml.metrics import attack_recall_slices, binary_metrics


def test_metrics_counts_f1_and_ap_are_not_trapezoidal_pr_auc():
    report = binary_metrics([0, 0, 1, 1], [.1, .4, .35, .8], .5)
    assert report['confusion_matrix'] == {'TP': 1, 'FP': 0, 'TN': 2, 'FN': 1}
    assert report['samples'] == 4 and report['positive_samples'] == 2
    assert report['precision'] == 1 and report['recall'] == .5 and report['fpr'] == 0
    assert report['f1'] == pytest.approx(2 / 3)
    assert report['f2'] == pytest.approx(5 / 9)
    assert report['average_precision'] == pytest.approx(5 / 6)
    assert report['pr_auc_trapezoid'] == pytest.approx(19 / 24)


def test_no_predicted_positive_keeps_undefined_precision():
    report = binary_metrics([0, 1], [.1, .2], .5)
    assert report['precision'] is None
    assert report['recall'] == report['f1'] == report['f2'] == 0


def test_zero_class_denominators_are_explicit():
    no_attacks = binary_metrics([0, 0], [.1, .8], .5)
    assert no_attacks['recall'] is no_attacks['average_precision'] is no_attacks['pr_auc_trapezoid'] is None
    assert no_attacks['fpr'] == .5
    assert binary_metrics([1, 1], [.2, .8], .5)['fpr'] is None


@pytest.mark.parametrize('y,scores', [([], []), ([0], [.1, .2]), ([2], [.5]),
                                    ([1], [np.nan]), ([0], [np.inf]), ([0], [1.1])])
def test_invalid_metric_inputs_fail_instead_of_reporting_success(y, scores):
    with pytest.raises(ValueError):
        binary_metrics(y, scores, .5)


def test_attack_slices_keep_rare_sample_counts_and_uncertainty():
    slices = attack_recall_slices([0, 1, 1, 1], [0, 1, 0, 1], ['Normal', 'Analysis', 'Analysis', 'Worms'])
    assert sum(s['samples'] for s in slices) == 3
    assert slices[0]['samples'] == 2 and slices[0]['recall'] == .5
    assert slices[1]['samples'] == 1 and slices[1]['recall'] == 1
    assert 0 < slices[1]['recall_wilson_95'][0] < 1
    assert slices[1]['recall_wilson_95'][1] == pytest.approx(1)
