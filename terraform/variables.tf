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
  description = "Token criptográfico activo para validación de origen entre CloudFront y Lambda STAC Search"
  type        = string
  default     = "cit-uai-stac-sec-174c2ad7b2209e9dcc19fbe15f4d8358ef8e0073a1895834"
  sensitive   = true
}

variable "cloudwatch_egress_threshold_gb" {
  description = "Umbral de anomalía de descarga en gigabytes por hora para la alarma gratuita de CloudWatch"
  type        = number
  default     = 25
}

variable "rate_limit_general" {
  description = "Límite de peticiones por IP en 5 minutos para tráfico general (si WAF está activo)"
  type        = number
  default     = 2000
}

variable "rate_limit_downloads" {
  description = "Límite de descargas por IP en 5 minutos en rutas /download/ (si WAF está activo)"
  type        = number
  default     = 500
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
