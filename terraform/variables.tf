variable "aws_region" {
  description = "Región primaria de AWS para los recursos de la IDE CIT"
  type        = string
  default     = "us-east-1"
}

variable "domain_name" {
  description = "Nombre de dominio canónico institucional"
  type        = string
  default     = "ide.cit.uai.cl"
}

variable "project_name" {
  description = "Identificador del proyecto"
  type        = string
  default     = "ide-cit"
}

variable "environment" {
  description = "Ambiente de despliegue"
  type        = string
  default     = "production"
}

variable "enable_waf" {
  description = "Habilitar AWS WAFv2 ($5/mes base + $1/regla). Activado para blindaje perimetral y mitigación L7."
  type        = bool
  default     = true
}

variable "origin_verify_token" {
  description = "Token criptográfico activo para validación de origen entre CloudFront y Lambda STAC Search (suministrar vía TF_VAR_origin_verify_token o secrets manager, nunca hardcodear en Git)"
  type        = string
  default     = null
  sensitive   = true
}

variable "cloudwatch_egress_threshold_gb" {
  description = "Umbral de anomalía de descarga en gigabytes por hora para la alarma gratuita de CloudWatch"
  type        = number
  default     = 25
}

variable "rate_limit_general" {
  description = "Límite de peticiones por IP en 5 minutos para tráfico general calibrado a uso humano (si WAF está activo)"
  type        = number
  default     = 300
}

variable "rate_limit_downloads" {
  description = "Límite de descargas por IP en 5 minutos en rutas /download/ calibrado a uso GIS humano (si WAF está activo)"
  type        = number
  default     = 100
}

variable "alert_email" {
  description = "Correo electrónico institucional para recepción de alertas FinOps y CloudWatch"
  type        = string
  default     = "investigacioncit@uai.cl"
}

variable "budget_limit_usd" {
  description = "Límite mensual del presupuesto AWS en USD"
  type        = number
  default     = 10.0
}

variable "log_retention_days" {
  description = "Días de retención para los logs de acceso antes de su purga automática"
  type        = number
  default     = 90
}
