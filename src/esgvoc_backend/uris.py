import html
import inspect
import re
from collections.abc import Callable
from typing import Annotated, Any, get_args, get_origin

import esgvoc.api.projects as projects
from esgvoc.api.data_descriptors import DATA_DESCRIPTOR_CLASS_MAPPING
from esgvoc.api.data_descriptors.data_descriptor import DataDescriptor
from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from esgvoc_backend.cache import COLLECTION_DATA_DESCRIPTOR_MAPPING, PROJECTS_CACHE, UNIVERSE_CACHE
from esgvoc_backend.constants import URI_PREFIX

router = APIRouter()


class Concept(BaseModel):
    id: str
    data_descriptor_id: str
    description: str | None
    references: dict[str, str]


def format_term(term: tuple[Any, str, DataDescriptor], accept_type: str | None) -> JSONResponse | HTMLResponse:
    if accept_type is not None and "application/json" in accept_type:
        return JSONResponse(content=term[0])
    else:
        return HTMLResponse(term[1])


def create_universe_term_end_point(data_descriptor_id: str) -> Callable:
    def _end_point(term_id: str, accept: Annotated[str | None, Header()] = None):
        if term_id in UNIVERSE_CACHE[data_descriptor_id]:
            return format_term(UNIVERSE_CACHE[data_descriptor_id][term_id], accept)
        else:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="term not found")

    return _end_point


def create_universe_term_routes():
    for data_descriptor_id, _ in UNIVERSE_CACHE.items():
        router.add_api_route(
            path=f"/universe/{data_descriptor_id}/{{term_id}}",
            endpoint=create_universe_term_end_point(data_descriptor_id),
            response_model=DATA_DESCRIPTOR_CLASS_MAPPING[data_descriptor_id],
            methods=["GET"],
        )


def create_project_term_end_point(project_id: str, collection_id: str) -> Callable:
    def _end_point(term_id: str, accept: Annotated[str | None, Header()] = None):
        if term_id in PROJECTS_CACHE[project_id][collection_id]:
            return format_term(PROJECTS_CACHE[project_id][collection_id][term_id], accept)
        else:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="term not found")

    return _end_point


def create_project_term_routes():
    for project_id, collection_contains in PROJECTS_CACHE.items():
        for collection_id, _ in collection_contains.items():
            data_descriptor_id = COLLECTION_DATA_DESCRIPTOR_MAPPING[collection_id]
            router.add_api_route(
                f"/{project_id}/{collection_id}/{{term_id}}",
                endpoint=create_project_term_end_point(project_id, collection_id),
                response_model=DATA_DESCRIPTOR_CLASS_MAPPING[data_descriptor_id],
                methods=["GET"],
            )


def _get_data_descriptor_classes(data_descriptor_id: str) -> list[type]:
    data_descriptor_class = DATA_DESCRIPTOR_CLASS_MAPPING.get(data_descriptor_id)
    if data_descriptor_class is None:
        return []
    # Some data descriptors are discriminated unions (e.g. experiment: CMIP7 | Legacy | Base),
    # wrapped into Annotated[Union[Annotated[cls, Tag], ...], Discriminator].
    if get_origin(data_descriptor_class) is Annotated:
        variants = get_args(get_args(data_descriptor_class)[0])
        return [get_args(v)[0] if get_origin(v) is Annotated else v for v in variants]
    return [data_descriptor_class]


def get_data_descriptor_description(data_descriptor_id: str) -> str | None:
    # The first variant holding a docstring is the reference one (CMIP7).
    for data_descriptor_class in _get_data_descriptor_classes(data_descriptor_id):
        if data_descriptor_class.__doc__:
            return inspect.cleandoc(data_descriptor_class.__doc__)
    return None


def _init_class_name_to_data_descriptor_id() -> dict[str, str]:
    """Map the class names quoted in the docstrings (e.g. Activity, ActivityCMIP7) to their data descriptor id."""
    result: dict[str, str] = dict()
    for data_descriptor_id in UNIVERSE_CACHE.keys():
        result["".join(part.capitalize() for part in data_descriptor_id.split("_"))] = data_descriptor_id
        for data_descriptor_class in _get_data_descriptor_classes(data_descriptor_id):
            result[data_descriptor_class.__name__] = data_descriptor_id
    return result


CLASS_NAME_TO_DATA_DESCRIPTOR_ID: dict[str, str] = _init_class_name_to_data_descriptor_id()

UNIVERSE_CONCEPT_URIS: dict[str, str] = {
    data_descriptor_id: f"{URI_PREFIX}/universe/{data_descriptor_id}" for data_descriptor_id in UNIVERSE_CACHE.keys()
}

# Sphinx cross-reference, e.g. :py:class:`Activity` or :py:class:`~esgvoc.api.data_descriptors.Activity`.
_SPHINX_REFERENCE_PATTERN = re.compile(r":py:\w+:`~?([\w.]+)`")


def _resolve_references(
    description: str | None, concept_uris: dict[str, str]
) -> tuple[str | None, dict[str, str], str]:
    """Return the description without Sphinx markup, its references to other concepts and its HTML version.

    concept_uris maps a data descriptor id to the URI of the concept to link to."""
    if description is None:
        return None, dict(), "No description available."
    references: dict[str, str] = dict()
    html_parts: list[str] = list()
    last = 0
    for match in _SPHINX_REFERENCE_PATTERN.finditer(description):
        name = match.group(1).split(".")[-1]
        html_parts.append(html.escape(description[last:match.start()]))
        uri = concept_uris.get(CLASS_NAME_TO_DATA_DESCRIPTOR_ID.get(name, ""))
        if uri:
            references[name] = uri
            html_parts.append(f'<a href="{uri}">{html.escape(name)}</a>')
        else:
            html_parts.append(html.escape(name))
        last = match.end()
    html_parts.append(html.escape(description[last:]))
    plain_description = _SPHINX_REFERENCE_PATTERN.sub(lambda m: m.group(1).split(".")[-1], description)
    return plain_description, references, "".join(html_parts)


def create_concept(concept_id: str, data_descriptor_id: str, concept_uris: dict[str, str]) -> tuple[Concept, str]:
    description, references, html_description = _resolve_references(
        get_data_descriptor_description(data_descriptor_id), concept_uris
    )
    concept = Concept(id=concept_id, data_descriptor_id=data_descriptor_id,
                      description=description, references=references)
    concept_html = (
        "<!DOCTYPE html>\n<html>\n<body>\n"
        f"<h1>{html.escape(concept_id)}</h1>\n"
        f"<p>data descriptor: {html.escape(data_descriptor_id)}</p>\n"
        f"<pre>{html_description}</pre>\n"
        "</body>\n</html>"
    )
    return concept, concept_html


def format_concept(concept: tuple[Concept, str], accept_type: str | None) -> JSONResponse | HTMLResponse:
    if accept_type is not None and "application/json" in accept_type:
        return JSONResponse(content=concept[0].model_dump())
    else:
        return HTMLResponse(concept[1])


def create_concept_end_point(concept: tuple[Concept, str]) -> Callable:
    def _end_point(accept: Annotated[str | None, Header()] = None):
        return format_concept(concept, accept)

    return _end_point


def add_concept_route(path: str, concept: tuple[Concept, str]) -> None:
    end_point = create_concept_end_point(concept)
    router.add_api_route(path, endpoint=end_point, response_model=Concept, methods=["GET"])
    # Also serve the trailing slash version without a redirection.
    router.add_api_route(f"{path}/", endpoint=end_point, response_model=Concept, methods=["GET"],
                         include_in_schema=False)


def create_universe_concept_routes():
    for data_descriptor_id in UNIVERSE_CACHE.keys():
        concept = create_concept(data_descriptor_id, data_descriptor_id, UNIVERSE_CONCEPT_URIS)
        add_concept_route(f"/universe/{data_descriptor_id}", concept)


def create_project_concept_routes():
    for project_id, collection_contains in PROJECTS_CACHE.items():
        collection_data_descriptor_ids: dict[str, str] = dict()
        for collection_id in collection_contains.keys():
            data_descriptor_id = projects.get_data_descriptor_from_collection_in_project(
                project_id=project_id, collection_id=collection_id
            )
            if data_descriptor_id:
                collection_data_descriptor_ids[collection_id] = data_descriptor_id
        # References point to the project collection based on the referenced data descriptor.
        # Fall back to the universe when there is no such collection or several (ambiguous, e.g. regex).
        data_descriptor_collections: dict[str, list[str]] = dict()
        for collection_id, data_descriptor_id in collection_data_descriptor_ids.items():
            data_descriptor_collections.setdefault(data_descriptor_id, []).append(collection_id)
        concept_uris = dict(UNIVERSE_CONCEPT_URIS)
        for data_descriptor_id, collection_ids in data_descriptor_collections.items():
            if len(collection_ids) == 1:
                concept_uris[data_descriptor_id] = f"{URI_PREFIX}/{project_id}/{collection_ids[0]}"
        for collection_id, data_descriptor_id in collection_data_descriptor_ids.items():
            concept = create_concept(collection_id, data_descriptor_id, concept_uris)
            add_concept_route(f"/{project_id}/{collection_id}", concept)


# MAIN
create_universe_term_routes()
create_project_term_routes()
create_universe_concept_routes()
create_project_concept_routes()
