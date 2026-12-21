"""A JSON Schema validator for exactly the keywords the LeanWiki schemas use.

The gate runs in every clone, including fresh ones that install nothing but PyYAML. A gate that
needs `jsonschema` would fail there or be skipped, and a skipped gate reports clean. So this file
implements what the schemas use and raises on any keyword it does not implement: a schema cannot
grow a rule the validator silently ignores.
"""

import json
import re
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent / 'schemas'


class SchemaError(Exception):
    """The schema uses something this validator does not implement, or cannot be read."""


ANNOTATIONS = {'$schema', '$id', 'title', 'description', 'default', 'examples', '$comment'}
IMPLEMENTED = ANNOTATIONS | {
    'type', 'enum', 'const', 'pattern', 'minLength', 'maxLength', 'minimum', 'maximum',
    'format', 'items', 'minItems', 'maxItems', 'uniqueItems', 'required', 'properties',
    'additionalProperties', 'allOf', 'anyOf', 'not', 'if', 'then', 'else',
}

TYPES = {
    'object': lambda v: isinstance(v, dict),
    'array': lambda v: isinstance(v, list),
    'string': lambda v: isinstance(v, str),
    # JSON Schema counts 30.0 as an integer.
    'integer': lambda v: (isinstance(v, int) and not isinstance(v, bool))
    or (isinstance(v, float) and v.is_integer()),
    'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    'boolean': lambda v: isinstance(v, bool),
    'null': lambda v: v is None,
}


def _ecma(pattern: str) -> str:
    """JSON Schema patterns are ECMA 262, where `$` is the end of the string. In Python `$` also
    matches before a trailing newline, so "^[^\\n]+$" would accept a title ending in a newline.
    Rewrite an unescaped `$` outside a character class as `\\Z`."""
    out, esc, cls = [], False, False
    for ch in pattern:
        if esc:
            out.append(ch)
            esc = False
        elif ch == '\\':
            out.append(ch)
            esc = True
        elif ch == '[':
            cls = True
            out.append(ch)
        elif ch == ']':
            cls = False
            out.append(ch)
        elif ch == '$' and not cls:
            out.append(r'\Z')
        else:
            out.append(ch)
    return ''.join(out)


def _format_ok(fmt: str, value: str) -> bool:
    if fmt == 'date':
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            return False
        try:
            date.fromisoformat(value)
            return True
        except ValueError:
            return False
    if fmt == 'date-time':
        try:
            return 'T' in value and datetime.fromisoformat(value).tzinfo is not None
        except ValueError:
            return False
    raise SchemaError(f'format "{fmt}" is not implemented')


def validate(value, schema, where: str = '') -> list:
    """Error strings for `value` against `schema`; empty means valid."""
    at = where or '(top)'
    if schema is True:
        return []
    if schema is False:
        return [f'{at}: not allowed here']
    unknown = set(schema) - IMPLEMENTED
    if unknown:
        raise SchemaError(f'keyword(s) {", ".join(sorted(unknown))} are not implemented')

    errors = []
    t = schema.get('type')
    if t is not None:
        if t not in TYPES:
            raise SchemaError(f'type "{t}" is not implemented')
        if not TYPES[t](value):
            return [f'{at}: expected {t}, got {type(value).__name__} ({value!r})']
    if 'enum' in schema and value not in schema['enum']:
        errors.append(f'{at}: "{value}" is not one of {", ".join(map(str, schema["enum"]))}')
    if 'const' in schema and value != schema['const']:
        errors.append(f'{at}: must be "{schema["const"]}"')

    if isinstance(value, str):
        if 'minLength' in schema and len(value) < schema['minLength']:
            errors.append(f'{at}: shorter than {schema["minLength"]} characters')
        if 'maxLength' in schema and len(value) > schema['maxLength']:
            errors.append(f'{at}: longer than {schema["maxLength"]} characters')
        if 'pattern' in schema and not re.search(_ecma(schema['pattern']), value):
            errors.append(f'{at}: "{value}" does not match {schema["pattern"]}')
        if 'format' in schema and not _format_ok(schema['format'], value):
            errors.append(f'{at}: "{value}" is not a valid {schema["format"]}')

    if TYPES['number'](value):
        if 'minimum' in schema and value < schema['minimum']:
            errors.append(f'{at}: {value} is below {schema["minimum"]}')
        if 'maximum' in schema and value > schema['maximum']:
            errors.append(f'{at}: {value} is above {schema["maximum"]}')

    if isinstance(value, list):
        if 'minItems' in schema and len(value) < schema['minItems']:
            errors.append(f'{at}: needs at least {schema["minItems"]} item(s)')
        if 'maxItems' in schema and len(value) > schema['maxItems']:
            errors.append(f'{at}: allows at most {schema["maxItems"]} item(s)')
        if schema.get('uniqueItems'):
            seen = [json.dumps(v, sort_keys=True, default=str) for v in value]
            if len(seen) != len(set(seen)):
                errors.append(f'{at}: items must be unique')
        if 'items' in schema:
            for i, item in enumerate(value):
                errors += validate(item, schema['items'], f'{where}[{i}]')

    if isinstance(value, dict):
        for req in schema.get('required', []):
            if req not in value:
                errors.append(f'{at}: missing required field `{req}`')
        props = schema.get('properties', {})
        for key, sub in props.items():
            if key in value:
                errors += validate(value[key], sub, f'{where}.{key}' if where else key)
        extra = schema.get('additionalProperties', True)
        for key in value:
            if key in props:
                continue
            if extra is False:
                errors.append(f'{at}: unknown field `{key}`')
            elif isinstance(extra, dict):
                errors += validate(value[key], extra, f'{where}.{key}' if where else key)

    for sub in schema.get('allOf', []):
        errors += validate(value, sub, where)
    if 'anyOf' in schema and not any(not validate(value, s, where) for s in schema['anyOf']):
        errors.append(f'{at}: matches none of the allowed shapes')
    if 'not' in schema and not validate(value, schema['not'], where):
        errors.append(f'{at}: matches a shape that is not allowed')
    if 'if' in schema:
        branch = 'then' if not validate(value, schema['if'], where) else 'else'
        if branch in schema:
            errors += validate(value, schema[branch], where)
    return errors


def load(name: str, domains=None) -> dict:
    """A schema from the engine's schemas/ folder. For `record`, the allowed domains are the ones
    leanwiki.yaml lists, so a record in an unknown domain fails validation."""
    path = HERE / f'{name}.json'
    try:
        schema = json.loads(path.read_text(encoding='utf-8'))
    except OSError:
        raise SchemaError(f'the engine has no schema {name}.json; reinstall it with init') from None
    except json.JSONDecodeError as e:
        raise SchemaError(f'{name}.json does not parse ({e})') from None
    if name == 'record' and domains is not None:
        schema['properties']['domains']['items'] = {'enum': list(domains)}
    return schema
