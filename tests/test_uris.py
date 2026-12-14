from typing import Any, Generator

import pytest

import esgvoc_backend.uris as uris
from tests.utils import client_factory

router = uris.router

@pytest.fixture(scope='module')
def client(request):
    return client_factory(request, router, False)


_SOME_URIS = [
    'cmip6plus/variable_id/bsi',
    'cmip6/activity_id/c4mip',
    'universe/institution/ipsl',
    'universe/grid/gn',
    'universe/variable/arag',
]


def _provide_uris() -> Generator:
    for expression in _SOME_URIS:
        yield expression


@pytest.fixture(params=_provide_uris())
def uri(request) -> dict[str, Any]:
    return request.param


def test_uris(client, uri) -> None:
    result = client.get(url=uri)
    result.raise_for_status()


_SOME_CONCEPT_URIS = [
    ('universe/experiment', 'experiment'),
    ('universe/experiment/', 'experiment'),
    ('universe/institution', 'institution'),
    ('cmip6plus/institution_id', 'organisation'),
    ('cmip6/activity_id/', 'activity'),
]


@pytest.fixture(params=_SOME_CONCEPT_URIS)
def concept_uri(request) -> tuple[str, str]:
    return request.param


def test_concept_uris(client, concept_uri) -> None:
    uri, data_descriptor_id = concept_uri
    result = client.get(url=uri, headers={'accept': 'application/json'})
    result.raise_for_status()
    content = result.json()
    assert content['data_descriptor_id'] == data_descriptor_id
    assert content['description']
    result = client.get(url=uri)
    result.raise_for_status()
    assert result.headers['content-type'].startswith('text/html')


def test_unknown_concept_uri(client) -> None:
    result = client.get(url='universe/not_a_concept')
    assert result.status_code == 404


def test_concept_references(client) -> None:
    content = client.get(url='universe/experiment', headers={'accept': 'application/json'}).json()
    assert ':py:class:' not in content['description']
    assert content['references']['Activity'] == '/resource/universe/activity'
    assert content['references']['Experiment'] == '/resource/universe/experiment'
    result = client.get(url='universe/experiment')
    assert '<a href="/resource/universe/activity">Activity</a>' in result.text


def test_project_concept_references(client) -> None:
    content = client.get(url='cmip6/experiment_id', headers={'accept': 'application/json'}).json()
    assert content['references']['Activity'] == '/resource/cmip6/activity_id'
    assert content['references']['Experiment'] == '/resource/cmip6/experiment_id'
