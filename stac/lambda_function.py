# -*- coding: utf-8 -*-
import json
import re
import os
import hmac
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger()
logger.setLevel(logging.INFO)

with open("stac_items_index.json", "r", encoding="utf-8") as f:
    ITEMS_INDEX = json.load(f)

CONFORMANCE_CLASSES = [
    "https://api.stacspec.org/v1.0.0/core",
    "https://api.stacspec.org/v1.0.0/collections",
    "https://api.stacspec.org/v1.0.0/item-search",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/core",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/oas30",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/geojson"
]

CORS_HEADERS = {
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS, HEAD",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, Range, X-CIT-Origin-Verify",
    "Cache-Control": "public, max-age=60, s-maxage=300"
}

ORIGIN_VERIFY_HEADER = "x-cit-origin-verify"

def get_valid_origin_tokens() -> List[str]:
    """Obtiene la lista de tokens válidos para rotación criptográfica con cero downtime."""
    raw = os.environ.get("ORIGIN_VERIFY_TOKENS", "")
    tokens = [t.strip() for t in raw.split(",") if t.strip()]
    single = os.environ.get("ORIGIN_VERIFY_TOKEN", "cit-uai-stac-sec-token-2026-auth-prod").strip()
    if single and single not in tokens:
        tokens.append(single)
    return tokens

def is_authorized_origin(incoming_token: str) -> bool:
    """Valida el token entrante en tiempo constante contra todos los tokens autorizados."""
    if not incoming_token:
        return False
    for expected in get_valid_origin_tokens():
        if hmac.compare_digest(incoming_token, expected):
            return True
    return False

MAX_BODY_SIZE_BYTES = 65536  # 64 KB max payload size

def parse_iso_datetime(dt_str: str) -> Optional[datetime]:
    if not dt_str:
        return None
    dt_str = dt_str.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(dt_str)
    except Exception:
        if re.match(r"^\d{4}$", dt_str):
            return datetime(int(dt_str), 1, 1)
        elif re.match(r"^\d{4}-\d{2}-\d{2}$", dt_str):
            parts = [int(p) for p in dt_str.split("-")]
            return datetime(parts[0], parts[1], parts[2])
    return None

def bbox_intersects(b1: List[float], b2: List[float]) -> bool:
    if len(b1) < 4 or len(b2) < 4:
        return False
    return (b1[0] <= b2[2] and b1[2] >= b2[0] and b1[1] <= b2[3] and b1[3] >= b2[1])

def datetime_intersects(item_dt_range: Tuple[Optional[datetime], Optional[datetime]], query_dt_range: Tuple[Optional[datetime], Optional[datetime]]) -> bool:
    i_start, i_end = item_dt_range
    q_start, q_end = query_dt_range
    if q_start and i_end and i_end < q_start:
        return False
    if q_end and i_start and i_start > q_end:
        return False
    return True

def parse_query_datetime(dt_param: str) -> Tuple[Optional[datetime], Optional[datetime]]:
    if not dt_param:
        return (None, None)
    if "/" in dt_param:
        parts = dt_param.split("/")
        if len(parts) != 2:
            return (None, None)
        start = parse_iso_datetime(parts[0]) if parts[0] and parts[0] != ".." else None
        if parts[0] and parts[0] != ".." and start is None:
            return (None, None)
        end = parse_iso_datetime(parts[1]) if parts[1] and parts[1] != ".." else None
        if parts[1] and parts[1] != ".." and end is None:
            return (None, None)
        return (start, end)
    else:
        dt = parse_iso_datetime(dt_param)
        return (dt, dt)

def validate_and_normalize_bbox(coords_raw: List[Any]) -> Tuple[Optional[List[float]], Optional[str]]:
    """Valida tipos, rangos WGS84 y orden geográfico. Normaliza a 4 decimales (~11m)."""
    if len(coords_raw) != 4:
        return None, "bbox must contain exactly 4 coordinates: [min_lon, min_lat, max_lon, max_lat]"
    try:
        coords = [float(x) for x in coords_raw]
    except (ValueError, TypeError):
        return None, "bbox values must be numeric floating-point numbers"
    
    min_lon, min_lat, max_lon, max_lat = coords
    if not (-180.0 <= min_lon <= 180.0 and -180.0 <= max_lon <= 180.0):
        return None, f"Longitude coordinates out of WGS84 range [-180, 180]: min_lon={min_lon}, max_lon={max_lon}"
    if not (-90.0 <= min_lat <= 90.0 and -90.0 <= max_lat <= 90.0):
        return None, f"Latitude coordinates out of WGS84 range [-90, 90]: min_lat={min_lat}, max_lat={max_lat}"
    if min_lon > max_lon:
        return None, f"Invalid bbox: min_lon ({min_lon}) cannot be greater than max_lon ({max_lon})"
    if min_lat > max_lat:
        return None, f"Invalid bbox: min_lat ({min_lat}) cannot be greater than max_lat ({max_lat})"
        
    return [round(min_lon, 4), round(min_lat, 4), round(max_lon, 4), round(max_lat, 4)], None

def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    try:
        # CONTROL 1: Origin Cloaking con comparación en tiempo constante (CWE-208 / OWASP ASVS V1.1)
        headers = {str(k).lower(): str(v) for k, v in (event.get("headers") or {}).items()}
        incoming_token = headers.get(ORIGIN_VERIFY_HEADER, "")
        if not is_authorized_origin(incoming_token):
            logger.warning("Intento de acceso denegado por Origin Cloaking. Token no coincide o ausente.")
            return {
                "statusCode": 403,
                "headers": {"Content-Type": "application/json; charset=utf-8"},
                "body": json.dumps({
                    "code": "Forbidden",
                    "description": "Direct invocation is not authorized. Access must route through CloudFront edge (https://ide.cit.uai.cl/stac/search)"
                })
            }

        # CONTROL 2: Validación estricta de método HTTP (RFC 7231 / Cero Method Confusion)
        method = (event.get("requestContext", {}).get("http", {}).get("method") or event.get("httpMethod") or "GET").upper()
        raw_path = event.get("rawPath") or event.get("path", "")
        
        ALLOWED_METHODS = ["GET", "POST", "HEAD", "OPTIONS"]
        if method not in ALLOWED_METHODS:
            return {
                "statusCode": 405,
                "headers": {
                    "Content-Type": "application/json; charset=utf-8",
                    "Allow": ", ".join(ALLOWED_METHODS)
                },
                "body": json.dumps({
                    "code": "MethodNotAllowed",
                    "description": f"HTTP method {method} is not supported on this resource. Allowed methods: {', '.join(ALLOWED_METHODS)}"
                })
            }
            
        if method == "OPTIONS":
            return {
                "statusCode": 200,
                "headers": CORS_HEADERS,
                "body": ""
            }
            
        # Endpoint /conformance
        if "conformance" in raw_path:
            body_content = json.dumps({"conformsTo": CONFORMANCE_CLASSES}, ensure_ascii=False) if method != "HEAD" else ""
            return {
                "statusCode": 200,
                "headers": {**CORS_HEADERS, "Content-Type": "application/json; charset=utf-8"},
                "body": body_content
            }

        # Endpoint /collections (15 colecciones: 13 maestras + 1 preparatoria + 1 unificadora)
        if raw_path.rstrip("/").endswith("/collections"):
            colls = []
            for it in ITEMS_INDEX:
                colls.append({
                    "id": it["collection"],
                    "type": "Collection",
                    "stac_version": "1.0.0",
                    "title": it["properties"].get("title"),
                    "description": it["properties"].get("description"),
                    "license": "CC-BY-4.0",
                    "extent": {
                        "spatial": {"bbox": [it["bbox"]]},
                        "temporal": {"interval": [[it["properties"].get("start_datetime"), it["properties"].get("end_datetime")]]}
                    },
                    "links": it.get("links", []),
                    "assets": it.get("assets", {})
                })
            colls.append({
                "id": "cit-uai-ide-collections",
                "type": "Collection",
                "stac_version": "1.0.0",
                "title": "Colección Unificada — Matrices Territoriales Oficiales CIT-UAI (13 Coberturas Maestras)",
                "description": "Colección unificadora de las 13 coberturas maestras oficiales descargables en producción de la IDE CIT-UAI.",
                "license": "CC-BY-4.0",
                "extent": {
                    "spatial": {"bbox": [[-109.45, -56.53, -66.41, -17.50]]},
                    "temporal": {"interval": [["2017-01-01T00:00:00Z", "2026-12-31T23:59:59Z"]]}
                },
                "links": [
                    {"rel": "self", "type": "application/json", "href": "https://ide.cit.uai.cl/stac/collection.json"},
                    {"rel": "root", "type": "application/json", "href": "https://ide.cit.uai.cl/stac/catalog.json"}
                ],
                "assets": {}
            })
            body_content = json.dumps({"collections": colls, "links": [{"rel": "root", "href": "https://ide.cit.uai.cl/stac/catalog.json"}, {"rel": "self", "href": "https://ide.cit.uai.cl/stac/collections"}]}, ensure_ascii=False) if method != "HEAD" else ""
            return {
                "statusCode": 200,
                "headers": {**CORS_HEADERS, "Content-Type": "application/json; charset=utf-8"},
                "body": body_content
            }

        # Endpoint /search
        bbox = None
        datetime_range = None
        collections = None
        ids = None
        limit = 10
        
        # 1. Parsear GET query parameters con validación estricta OGC API / STAC 1.0.0
        query_params = event.get("queryStringParameters") or {}
        if query_params:
            if "bbox" in query_params:
                raw_coords = query_params["bbox"].split(",")
                bbox, err = validate_and_normalize_bbox(raw_coords)
                if err:
                    return {
                        "statusCode": 400,
                        "headers": {"Content-Type": "application/json; charset=utf-8"},
                        "body": json.dumps({"code": "InvalidParameterValue", "description": err})
                    }
            if "datetime" in query_params:
                dt_raw = str(query_params["datetime"]).strip()
                if not dt_raw:
                    return {
                        "statusCode": 400,
                        "headers": {"Content-Type": "application/json; charset=utf-8"},
                        "body": json.dumps({"code": "InvalidParameterValue", "description": "datetime parameter cannot be empty"})
                    }
                datetime_range = parse_query_datetime(dt_raw)
                if datetime_range == (None, None) and dt_raw not in ("../..", ".."):
                    return {
                        "statusCode": 400,
                        "headers": {"Content-Type": "application/json; charset=utf-8"},
                        "body": json.dumps({"code": "InvalidParameterValue", "description": f"Invalid ISO-8601 datetime or interval: {dt_raw}"})
                    }
                if datetime_range[0] and datetime_range[1] and datetime_range[0] > datetime_range[1]:
                    return {
                        "statusCode": 400,
                        "headers": {"Content-Type": "application/json; charset=utf-8"},
                        "body": json.dumps({"code": "InvalidParameterValue", "description": "datetime start cannot be greater than end"})
                    }
            if "collections" in query_params:
                collections = [re.sub(r"[^a-zA-Z0-9_\-]", "", c.strip()) for c in query_params["collections"].split(",") if c.strip()]
            if "ids" in query_params:
                ids = [re.sub(r"[^a-zA-Z0-9_\-]", "", i.strip()) for i in query_params["ids"].split(",") if i.strip()]
            if "limit" in query_params:
                try:
                    val_lim = int(query_params["limit"])
                    if val_lim < 1 or val_lim > 10000:
                        return {
                            "statusCode": 400,
                            "headers": {"Content-Type": "application/json; charset=utf-8"},
                            "body": json.dumps({"code": "InvalidParameterValue", "description": "limit must be an integer between 1 and 10000"})
                        }
                    limit = min(val_lim, 100)
                except (ValueError, TypeError):
                    return {
                        "statusCode": 400,
                        "headers": {"Content-Type": "application/json; charset=utf-8"},
                        "body": json.dumps({"code": "InvalidParameterValue", "description": "limit must be a valid positive integer"})
                    }
                    
        # 2. Parsear y Validar POST body (Protección contra Payload Bombs, Type Confusion y ReDoS)
        if method == "POST":
            raw_body = event.get("body") or ""
            if len(raw_body) > MAX_BODY_SIZE_BYTES:
                return {
                    "statusCode": 413,
                    "headers": {"Content-Type": "application/json; charset=utf-8"},
                    "body": json.dumps({"code": "PayloadTooLarge", "description": f"Request body exceeds maximum allowed size of {MAX_BODY_SIZE_BYTES} bytes"})
                }
            if raw_body:
                try:
                    body = json.loads(raw_body)
                    if not isinstance(body, dict):
                        return {
                            "statusCode": 400,
                            "headers": {"Content-Type": "application/json; charset=utf-8"},
                            "body": json.dumps({"code": "InvalidRequestBody", "description": "JSON body must be an object"})
                        }
                    if "bbox" in body:
                        if not isinstance(body["bbox"], list):
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": "bbox must be an array of numbers"})
                            }
                        bbox, err = validate_and_normalize_bbox(body["bbox"])
                        if err:
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": err})
                            }
                    if "datetime" in body:
                        if not isinstance(body["datetime"], str) or not body["datetime"].strip():
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": "datetime must be a non-empty ISO-8601 string"})
                            }
                        dt_raw = body["datetime"].strip()
                        datetime_range = parse_query_datetime(dt_raw)
                        if datetime_range == (None, None) and dt_raw not in ("../..", ".."):
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": f"Invalid ISO-8601 datetime or interval: {dt_raw}"})
                            }
                        if datetime_range[0] and datetime_range[1] and datetime_range[0] > datetime_range[1]:
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": "datetime start cannot be greater than end"})
                            }
                    if "collections" in body:
                        if not isinstance(body["collections"], list) or not all(isinstance(x, str) for x in body["collections"]):
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": "collections must be an array of strings"})
                            }
                        collections = [re.sub(r"[^a-zA-Z0-9_\-]", "", c) for c in body["collections"] if c.strip()]
                    if "ids" in body:
                        if not isinstance(body["ids"], list) or not all(isinstance(x, str) for x in body["ids"]):
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": "ids must be an array of strings"})
                            }
                        ids = [re.sub(r"[^a-zA-Z0-9_\-]", "", i) for i in body["ids"] if i.strip()]
                    if "limit" in body:
                        if isinstance(body["limit"], bool) or not isinstance(body["limit"], int) or body["limit"] < 1 or body["limit"] > 10000:
                            return {
                                "statusCode": 400,
                                "headers": {"Content-Type": "application/json; charset=utf-8"},
                                "body": json.dumps({"code": "InvalidParameterValue", "description": "limit must be an integer between 1 and 10000"})
                            }
                        limit = min(body["limit"], 100)
                except json.JSONDecodeError:
                    return {
                        "statusCode": 400,
                        "headers": {"Content-Type": "application/json; charset=utf-8"},
                        "body": json.dumps({"code": "InvalidRequestBody", "description": "Malformed JSON in request body"})
                    }

        # 3. Filtrar de forma determinística
        matched = []
        for it in ITEMS_INDEX:
            if ids:
                if it["id"] not in ids and it["collection"] not in ids:
                    continue
            if collections:
                if it["collection"] not in collections:
                    continue
            if bbox:
                if not bbox_intersects(it["bbox"], bbox):
                    continue
            if datetime_range:
                it_start = parse_iso_datetime(it["properties"].get("start_datetime"))
                it_end = parse_iso_datetime(it["properties"].get("end_datetime"))
                if not datetime_intersects((it_start, it_end), datetime_range):
                    continue
            matched.append(it)
            
        returned = matched[:limit]
        
        response_data = {
            "type": "FeatureCollection",
            "stac_version": "1.0.0",
            "stac_extensions": [],
            "context": {
                "returned": len(returned),
                "limit": limit,
                "matched": len(matched)
            },
            "numberMatched": len(matched),
            "numberReturned": len(returned),
            "features": returned,
            "links": [
                {
                    "rel": "self",
                    "type": "application/geo+json",
                    "href": "https://ide.cit.uai.cl/stac/search"
                },
                {
                    "rel": "root",
                    "type": "application/json",
                    "href": "https://ide.cit.uai.cl/stac/catalog.json"
                },
                {
                    "rel": "conformance",
                    "type": "application/json",
                    "href": "https://ide.cit.uai.cl/stac/conformance"
                }
            ]
        }
        
        body_content = json.dumps(response_data, ensure_ascii=False) if method != "HEAD" else ""
        return {
            "statusCode": 200,
            "headers": CORS_HEADERS,
            "body": body_content
        }
    except Exception as e:
        logger.error(f"Error interno no controlado en STAC Search: {e}", exc_info=True)
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json; charset=utf-8"},
            "body": json.dumps({
                "code": "InternalServerError",
                "description": "An unexpected error occurred while processing the spatial search request."
            })
        }
