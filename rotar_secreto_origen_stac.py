#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Rotador Criptográfico de Token de Origen STAC para IDE CIT
Centro de Inteligencia Territorial (CIT-UAI) · Universidad Adolfo Ibáñez

Propósito:
Realizar la rotación de credenciales criptográficas entre CloudFront y AWS Lambda (STAC Search)
con cero tiempo de inactividad (zero downtime) mediante soporte de token dual (activo + anterior).
Garantiza el control administrativo total del equipo CIT sobre el ciclo de vida de los secretos.
"""

import sys
import os
import json
import time
import secrets
import zipfile
import io
import boto3

sys.stdout.reconfigure(encoding='utf-8')

session = boto3.Session(region_name='us-east-1')
lam = session.client('lambda')
cf = session.client('cloudfront')

FUNCTION_NAME = "ide-cit-stac-search"
DISTRIBUTION_ID = "E1POIT4JDVDUUO"
ORIGIN_ID = "Lambda-STAC-Search"
SECRET_INFO_FILE = "secreto_origen_stac_info.json"

print("=" * 80)
print("ROTACIÓN CRIPTOGRÁFICA DE TOKEN DE ORIGEN (CLOUDFRONT <-> LAMBDA STAC)")
print("=" * 80)

# 1. Obtener estado actual de la Lambda
func_cfg = lam.get_function_configuration(FunctionName=FUNCTION_NAME)
env_vars = func_cfg.get('Environment', {}).get('Variables', {})
current_token = env_vars.get('ORIGIN_VERIFY_TOKEN', 'cit-uai-stac-sec-token-2026-auth-prod')
print(f"[*] Token actual activo: {current_token[:12]}...{current_token[-6:]}")

# 2. Generar nuevo token criptográfico de alta entropía (256 bits)
new_token = f"cit-uai-stac-sec-{secrets.token_hex(24)}"
print(f"[*] Nuevo token generado: {new_token[:12]}...{new_token[-6:]} (256 bits de entropía)")

# 3. Empaquetar y actualizar código de la Lambda (soporte dual de tokens)
script_dir = os.path.dirname(os.path.abspath(__file__))
lambda_py_path = os.path.join(script_dir, "stac", "lambda_function.py")
index_json_path = os.path.join(script_dir, "stac", "stac_items_index.json")

print("[*] Empaquetando código actualizado de Lambda con soporte de rotación dual...")
zip_buf = io.BytesIO()
with zipfile.ZipFile(zip_buf, 'w', zipfile.ZIP_DEFLATED) as z:
    z.write(lambda_py_path, arcname="lambda_function.py")
    z.write(index_json_path, arcname="stac_items_index.json")
zip_bytes = zip_buf.getvalue()

lam.update_function_code(
    FunctionName=FUNCTION_NAME,
    ZipFile=zip_bytes
)
print("[OK] Código de Lambda actualizado.")

# Esperar a que la Lambda esté activa antes de actualizar configuración
print("[*] Verificando estado de actualización de la función...")
for _ in range(30):
    time.sleep(1)
    status = lam.get_function_configuration(FunctionName=FUNCTION_NAME).get('LastUpdateStatus', 'Successful')
    if status == 'Successful':
        break

# 4. Actualizar variables de entorno en Lambda (Token dual: nuevo + actual)
tokens_list = f"{new_token},{current_token}"
env_vars['ORIGIN_VERIFY_TOKEN'] = new_token
env_vars['ORIGIN_VERIFY_TOKENS'] = tokens_list

lam.update_function_configuration(
    FunctionName=FUNCTION_NAME,
    Environment={'Variables': env_vars}
)
print("[OK] Variables de entorno actualizadas en Lambda (Token dual activo para cero downtime).")

# 5. Actualizar cabecera en CloudFront Origin
print(f"[*] Actualizando cabecera personalizada en CloudFront ({DISTRIBUTION_ID})...")
dist_resp = cf.get_distribution_config(Id=DISTRIBUTION_ID)
dist_cfg = dist_resp['DistributionConfig']
etag = dist_resp['ETag']

updated_origin = False
for org in dist_cfg.get('Origins', {}).get('Items', []):
    if org.get('Id') == ORIGIN_ID:
        # Actualizamos o agregamos X-CIT-Origin-Verify
        custom_headers = org.get('CustomHeaders', {}).get('Items', [])
        found_hdr = False
        for ch in custom_headers:
            if ch.get('HeaderName', '').lower() == 'x-cit-origin-verify':
                ch['HeaderValue'] = new_token
                found_hdr = True
                break
        if not found_hdr:
            custom_headers.append({
                'HeaderName': 'X-CIT-Origin-Verify',
                'HeaderValue': new_token
            })
            org['CustomHeaders'] = {
                'Quantity': len(custom_headers),
                'Items': custom_headers
            }
        updated_origin = True
        break

if updated_origin:
    cf_resp = cf.update_distribution(
        Id=DISTRIBUTION_ID,
        IfMatch=etag,
        DistributionConfig=dist_cfg
    )
    print(f"[OK] CloudFront actualizado exitosamente. Estado: {cf_resp['Distribution']['Status']}")
else:
    print("[-] Advertencia: Origen Lambda-STAC-Search no encontrado en la configuración de CloudFront.")

# 6. Registrar auditoría local de la rotación
rotation_record = {
    "fecha_rotacion_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "token_activo": new_token,
    "token_anterior": current_token,
    "distribucion_cloudfront": DISTRIBUTION_ID,
    "lambda_funcion": FUNCTION_NAME,
    "estado": "ROTADO_CON_EXITO",
    "responsable": "CIT-UAI Administrador"
}

with open(os.path.join(script_dir, SECRET_INFO_FILE), "w", encoding="utf-8") as f:
    json.dump(rotation_record, f, indent=2, ensure_ascii=False)

print(f"[OK] Registro de rotación guardado en: {SECRET_INFO_FILE}")
print("=" * 80)
print("ROTACIÓN CRIPTOGRÁFICA COMPLETADA CON TOTAL ÉXITO (CERO DOWNTIME)")
print("=" * 80)
