# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the transform listener linter."""

import pytest

from polymath_code_standard.checkers.ros.transform_listener_lint import check_transform_listener, find_violations

# Constructions that MUST be flagged.
FLAGGED = [
    '::tf2_ros::TransformListener l(b);',
    '::TransformListener l(b);',
    'auto l = std::make_shared<::tf2_ros::TransformListener>(b);',
    'tf2_ros::TransformListener listener(buffer);',
    'tf2_ros::TransformListener listener(buffer, false);',
    'tf2_ros::TransformListener listener(buffer, true);',
    'tf2_ros::TransformListener listener(buffer, false, true);',
    'TransformListener listener{buffer};',
    'auto l = tf2_ros::TransformListener(buffer);',
    'tf2_ros::TransformListener listener(buffer, node);',
    'tf2_ros::TransformListener listener(buffer, node, true);',
    'tf2_ros::TransformListener listener(buffer, *this, true);',
    'tf2_ros::TransformListener listener(buffer, node, spin);',
    'tf2_ros::StaticTransformListener listener(buffer);',
    'tf2_ros::StaticTransformListener listener(buffer, node);',
    'listener_ = std::make_shared<tf2_ros::TransformListener>(*buffer_);',
    'listener_ = std::make_unique<tf2_ros::TransformListener>(*buffer_, node);',
    'listener_(std::make_shared<tf2_ros::TransformListener>(*buffer_, node_)) {}',
    'auto l = new tf2_ros::TransformListener(buffer, node);',
    'tf2_ros::TransformListener l(buffer, base, logging, params, topics);',
    'tf2_ros::TransformListener l(buffer, base, logging, params, topics, true);',
    'tf2_ros::TransformListener l(buffer, base, logging, params, topics, spin, qos);',
]

# Constructions and references that MUST NOT be flagged.
CLEAN = [
    'tf2_ros::TransformListener listener(buffer, node, false);',
    'tf2_ros::TransformListener listener(buffer, *this, false);',
    'tf2_ros::TransformListener listener{buffer, node, false};',
    'TransformListener listener(buffer, node, false);',
    'auto l = tf2_ros::TransformListener(buffer, node, false);',
    'tf2_ros::TransformListener listener(buffer, node, false, true);',
    'tf2_ros::TransformListener listener(buffer, node, false, qos, options);',
    'tf2_ros::StaticTransformListener listener(buffer, node, false);',
    'listener_ = std::make_shared<tf2_ros::TransformListener>(*buffer_, node, false);',
    'listener_ = std::make_unique<tf2_ros::TransformListener>(*buffer_, node, false);',
    'listener_(std::make_shared<tf2_ros::TransformListener>(*buffer_, node_, false)) {}',
    'auto l = new tf2_ros::TransformListener(buffer, node, false);',
    'tf2_ros::TransformListener l(buffer, base, logging, params, topics, false);',
    'tf2_ros::TransformListener l(\n    buffer,\n    base,\n    logging,\n    params,\n    topics,\n    false);',
    'using Listener = tf2_ros::TransformListener;',
    'typedef tf2_ros::TransformListener Listener;',
    'std::shared_ptr<tf2_ros::TransformListener> listener_;',
    'std::unique_ptr<tf2_ros::TransformListener> listener_;',
    'tf2_ros::TransformListener * listener_;',
    'void f(const tf2_ros::TransformListener & listener);',
    'tf2_ros::TransformListener listener_;',
    '// tf2_ros::TransformListener listener(buffer);',
    '/* tf2_ros::TransformListener listener(buffer); */',
    'const char * s = "tf2_ros::TransformListener listener(buffer);";',
    'MyTransformListener listener(buffer);',
    'tf2_ros::MyTransformListener listener(buffer);',
]


@pytest.mark.parametrize('src', FLAGGED)
def test_flagged(src):
    assert find_violations(src), f'expected a violation for: {src}'


@pytest.mark.parametrize('src', CLEAN)
def test_clean(src):
    assert not find_violations(src), f'unexpected violation for: {src}'


def test_reports_type():
    assert find_violations('tf2_ros::StaticTransformListener l(buffer);') == [(1, 'StaticTransformListener')]


def test_nolint_suppresses(tmp_path):
    f = tmp_path / 'a.cpp'
    f.write_text('tf2_ros::TransformListener listener(buffer);  // NOLINT\n')
    assert check_transform_listener([str(f)]).passed


def test_check_reports_path_line_and_id(tmp_path):
    f = tmp_path / 'b.cpp'
    f.write_text('int main() {\n  tf2_ros::TransformListener listener(buffer);\n}\n')
    result = check_transform_listener([str(f)])
    assert not result.passed
    assert f'{f}:2:' in result.output
    assert 'TransformListener' in result.output
    assert 'spin_thread=false' in result.output
    assert result.output.endswith('[transform-listener]')


def test_multiline_ctor_is_flagged(tmp_path):
    f = tmp_path / 'c.cpp'
    f.write_text('tf2_ros::TransformListener listener(\n    buffer,\n    node);\n')
    assert not check_transform_listener([str(f)]).passed


def test_empty_file_list_skipped():
    assert check_transform_listener([]).skipped
