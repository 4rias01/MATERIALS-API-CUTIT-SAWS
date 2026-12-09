"""Catálogo de mensajes del product backlog V1.3.

Texto literal de los criterios de aceptación; no lo modifiquen sin el visto bueno del PO.
Cada constante se llama ``HU<historia>_C<criterio>[_<subcriterio>][_A|_B]``: la letra
distingue las alternativas de un mismo subcriterio ("... o ...", según corresponda).
El comentario de cada constante indica el criterio y el código HTTP con que se responde::

    # HU-01 · Registrar material ---------------------------------------------------------
    # c3 · 409 · marcadores: [Nombre]
    HU01_C3 = "El material con el nombre '[Nombre]' ya se encuentra registrado en el catálogo."

Los marcadores entre corchetes se reemplazan con ``formatear``::

    formatear(HU01_C3, Nombre="Acero 1045")
    formatear(HU01_C3, {"Nombre": "Acero 1045"})
"""

import re
from collections.abc import Mapping

# Mensajes de las historias de usuario ---------------------------------------------------
# (se agregan aquí a medida que se implementan las historias)

# HU-01 · Registrar material -------------------------------------------------------------
# c2.1 · 400
HU01_C2_1 = "El campo 'Nombre' es obligatorio. Por favor, ingréselo e intente nuevamente."
# c2.2 · 400
HU01_C2_2_A = "El campo 'Nombre' debe tener entre 3 y 100 caracteres."
# c2.2 · 400
HU01_C2_2_B = "El campo 'Nombre' contiene caracteres no permitidos."
# c2.3 · 400
HU01_C2_3_A = "El campo 'Categoría' es obligatorio. Por favor, ingréselo e intente nuevamente."
# c2.3 · 400 · marcadores: [valor]
HU01_C2_3_B = "La Categoría '[valor]' no es válida. Valores permitidos: Materia Prima, Componentes o Lubricantes."
# c2.4 · 400
HU01_C2_4_A = "El campo 'Unidad de medida' es obligatorio. Por favor, ingréselo e intente nuevamente."
# c2.4 · 400 · marcadores: [valor]
HU01_C2_4_B = "La Unidad de medida '[valor]' no es válida. Valores permitidos: und, g, kg, mL, L o m."
# c2.5 · 400
HU01_C2_5_A = "El campo 'Densidad' es obligatorio. Por favor, ingréselo e intente nuevamente."
# c2.5 · 400
HU01_C2_5_B = "El campo 'Densidad' debe ser un número positivo de máximo 4 caracteres."
# c2.6 · 400
HU01_C2_6_A = "El campo 'Pureza' es obligatorio. Por favor, ingréselo e intente nuevamente."
# c2.6 · 400
HU01_C2_6_B = "El campo 'Pureza' debe ser un número entre 0 y 100 de máximo 3 caracteres."
# c3 · 409 · marcadores: [Nombre]
HU01_C3 = "El material con el nombre '[Nombre]' ya se encuentra registrado en el catálogo."
# c5 · texto que responde Inventario (no lo devuelve esta API) · marcadores: [Nombre]
HU01_C5_RESPUESTA_INVENTARIO = "Ya existe un artículo con el nombre [Nombre]"
# c5 · 409 · marcadores: [Nombre]
HU01_C5 = "Inventario ya tiene registrado un artículo con el nombre '[Nombre]'. Indique un nombre diferente para el material."
# c6 · 503
HU01_C6 = "Error de comunicación con el módulo Inventario al registrar el material. Por favor reintente más tarde"
# c7 · 201 · marcadores: [Nombre], [SKU]
HU01_C7 = "Material '[Nombre]' registrado exitosamente con el SKU [SKU]."
# c8 · 500
HU01_C8 = "Error interno de conexión con la base de datos. Por favor reintente más tarde"


# HU-02 · Consultar materiales
HU02_C3 = "El valor del filtro de búsqueda '[NombreParametro]' es inválido. Por favor verifique los valores o tipos de datos ingresados."
HU02_C4 = "El material solicitado con ID '[IDIngresado]' no fue encontrado en el catálogo"
HU02_C5 = "Error de comunicación con la base de datos al consultar el material. TraceID: [traceId]"
HU02_C7 = "No se encontraron materiales que coincidan con los criterios indicados"


# HU-05 · Registrar fórmula --------------------------------------------------------------
HU05_C2_1 = "El campo 'Nombre' es obligatorio. Por favor, ingréselo e intente nuevamente."
HU05_C2_2 = "El campo 'Aplicación técnica' es obligatorio. Por favor, ingréselo e intente nuevamente."
HU05_C2_3 = "La fórmula debe estar compuesta por mínimo 2 materiales diferentes. Por favor, agregue los componentes e intente nuevamente."
HU05_C2_4 = "El campo 'Cantidad' del material '[IDMaterial]' es obligatorio. Por favor, ingréselo e intente nuevamente."
HU05_C3_1 = "La cantidad del material '[IDMaterial]' debe ser un número mayor que 0. Valor recibido: [Cantidad]."
HU05_C3_2 = "La cantidad del material '[IDMaterial]' admite máximo 6 dígitos enteros y 3 decimales. Valor recibido: [Cantidad]."
HU05_C4_1 = "La fórmula no puede registrarse. Los siguientes componentes no existen: [Lista de Materiales]."
HU05_C4_2 = "La fórmula no puede registrarse. Los siguientes componentes están en estado INACTIVO: [Lista de Materiales]."
HU05_C5 = (
    "La cantidad del material '[NombreMaterial]' debe ser un número entero, "
    "porque su unidad de medida es Unidad (und). Valor recibido: [Cantidad]."
)
HU05_C6_1 = "Ya existe una fórmula registrada con el nombre '[NombreIngresado]'. Indique un nombre único para la receta."
HU05_C6_2 = "Fórmula '[Nombre]' registrada exitosamente en estado BORRADOR con el código [form-NNN]."
HU05_C8 = "Error interno de conexión con la base de datos al registrar la fórmula. Por favor, reintente más tarde."
HU05_C9_1_A = "El campo 'Nombre' admite máximo 80 caracteres."
HU05_C9_1_B = "El campo 'Nombre' solo admite letras y espacios."
HU05_C9_2 = "El campo 'Aplicación técnica' admite máximo 200 caracteres."
HU05_C9_3 = "El material '[IDMaterial]' está repetido en la tabla de Componentes. Cada material debe aparecer una sola vez."
HU05_C9_4 = "El campo 'Unidad de medida' es de solo lectura: el sistema la toma del material registrado."

# HU-06 · Consultar fórmulas -------------------------------------------------------------
# c5.1 · 400 · marcadores: [NombreParametro]
HU06_C5_1 = "El valor del parámetro de búsqueda '[NombreParametro]' es inválido. Por favor, verifique el valor ingresado."
# c5.2 · 400 · marcadores: [NombreFiltro]
HU06_C5_2 = "El valor del filtro '[NombreFiltro]' no tiene un formato de fecha válido. Use el formato DD/MM/AAAA."
# c5.3 · 400 · marcadores: [NombreFiltro]
HU06_C5_3 = "En el filtro '[NombreFiltro]', la fecha inicial no puede ser posterior a la fecha final."
# c5.4 · 400 · marcadores: [Estado]
HU06_C5_4 = (
    "El estado '[Estado]' no es válido. Valores permitidos: BORRADOR, EVALUANDO_PATENTE, APROBADA, "
    "RECHAZADA_POR_INFRACCION o DESCONTINUADA."
)
# c5.5 · 400
HU06_C5_5 = "El texto de búsqueda no puede superar los 80 caracteres."
# c6.1 · 200 (listado vacío)
HU06_C6_1 = "No se encontraron fórmulas que coincidan con los criterios indicados"
# c6.2 · 404 · marcadores: [ID]
HU06_C6_2 = "La fórmula solicitada con ID '[ID]' no fue encontrada en el catálogo. Por favor, verifique el valor ingresado"
# c7 · 500
HU06_C7 = "Error interno de comunicación con la base de datos al consultar las fórmulas. Por favor, reintente más tarde"

# HU-07 · Modificar fórmula
HU07_NOMBRE_OBLIGATORIO = "El campo nombre es obligatorio, por favor, ingrésalo e intenta nuevamente."
HU07_APLICACION_OBLIGATORIA = "El campo aplicación técnica es obligatorio, por favor, ingrésalo e intenta nuevamente."
HU07_MINIMO_COMPONENTES = (
    "La fórmula debe estar compuesta por mínimo 2 materiales diferentes, por favor, agregue los componentes e intente nuevamente."
)
HU07_CANTIDAD_INVALIDA = (
    "La cantidad del material '[IDMaterial]' es obligatoria y debe ser un número mayor que 0, "
    "por favor, verifique las cantidades e intente nuevamente."
)
HU07_DIGITOS_CANTIDAD = (
    "La cantidad del material '[IDMaterial]' admite máximo 6 dígitos enteros y 3 decimales, "
    "por favor, verifique las cantidades e intente nuevamente."
)
HU07_MATERIAL_NO_DISPONIBLE = (
    "La fórmula no puede actualizarse porque contiene materiales inactivos o no registrados en el catálogo. "
    "Por favor, reemplace los componentes e intente nuevamente."
)
HU07_CANTIDAD_ENTERA = (
    "La cantidad del material '[NombreMaterial]' debe ser un número entero porque su unidad de medida es Unidad (und), "
    "por favor, verifique las cantidades e intente nuevamente."
)
HU07_ESTADO_INVALIDO = "La fórmula se encuentra en un estado que no permite modificaciones."
HU07_NO_ENCONTRADA = "La fórmula solicitada no fue encontrada en la base de datos."
HU07_EXITO = "Fórmula actualizada exitosamente."
HU07_ERROR_BD = "Error interno de conexión con la base de datos. Por favor reintente más tarde"
HU07_LONGITUD_NOMBRE = "El campo nombre admite máximo 80 caracteres, por favor, verifícalo e intenta nuevamente."
HU07_FORMATO_NOMBRE = "El campo nombre solo admite letras y espacios, por favor, verifícalo e intenta nuevamente."
HU07_LONGITUD_APLICACION = "El campo aplicación técnica admite máximo 200 caracteres, por favor, verifícalo e intenta nuevamente."
HU07_MATERIAL_REPETIDO = (
    "El material '[IDMaterial]' está repetido en la tabla de componentes, por favor, déjalo en una sola línea e intenta nuevamente."
)
HU07_SOLO_LECTURA = "Los campos código y unidad de medida son de solo lectura, por favor, retíralos e intenta nuevamente."


# HU-03 · Modificar material -------------------------------------------------------------
# c2.1 · 400
HU03_C2_1 = "El campo 'SKU' es de solo lectura y no puede ser modificado"
# c2.2 · 400
HU03_C2_2 = "El campo 'Unidad de medida' es de solo lectura y no puede ser modificado"
# c2.3 · 400
HU03_C2_3 = "El campo nombre es obligatorio, por favor, ingrésalo e intenta nuevamente"
# c2.4 · 400
HU03_C2_4_A = "El campo nombre debe tener entre 3 y 100 caracteres"
# c2.4 · 400
HU03_C2_4_B = "El campo nombre contiene caracteres no permitidos"
# c2.5 · 400 · marcadores: [valor]
HU03_C2_5 = "La categoría '[valor]' no es válida. Valores permitidos: Materia Prima, Componentes o Lubricantes"
# c2.6 · 400
HU03_C2_6 = "El campo densidad es obligatorio y debe contener un valor numérico positivo de máximo 4 caracteres"
# c2.7 · 400
HU03_C2_7 = "El campo pureza es obligatorio y debe estar en una escala de 0 a 100% con máximo 3 caracteres"
# c2.8 · 400
HU03_C2_8 = "El campo 'ID' es de solo lectura y no puede ser modificado"
# c3 · 409 · marcadores: [Nombre]
HU03_C3 = "El material con el nombre '[Nombre]' ya se encuentra registrado en el catálogo"
# c5 · 409 · marcadores: [Nombre]
HU03_C5 = "Inventario ya tiene registrado un artículo con el nombre '[Nombre]'. Indique un nombre diferente para el material"
# c6 · 503
HU03_C6 = "Error de comunicación con el módulo Inventario al actualizar el material. Por favor reintente más tarde"
# c7 · 200 · marcadores: [Nombre]
HU03_C7 = "Material '[Nombre]' actualizado exitosamente"
# c8 · 404 · marcadores: [id_material]
HU03_C8 = "El material solicitado con ID '[id_material]' no fue encontrado en el catálogo"
# c9 · 409
HU03_C9 = "No se pueden modificar materiales en estado INACTIVO. Debe reactivar el material antes de editar sus propiedades"
# c10 · 500
HU03_C10 = "Error interno al actualizar el material. La transacción fue cancelada"

# HU-04 · Inhabilitar material (borrado lógico) ------------------------------------------
# c2 · 200 · marcadores: [id_material]
HU04_C2 = "Material '[id_material]' inhabilitado exitosamente"
# c3 · 400
HU04_C3 = "La solicitud de inhabilitación contiene parámetros o una estructura no válida"
# c4 · 404 · marcadores: [id_material]
HU04_C4 = "El material solicitado con ID '[id_material]' no fue encontrado en el catálogo"
# c5 · 409
HU04_C5 = (
    "El material no puede inhabilitarse porque pertenece a fórmulas vigentes "
    "(en estado Borrador, Evaluando Patente o Aprobada)"
)
# c6 · 409 · marcadores: [id_material]
HU04_C6 = "El material '[id_material]' ya se encuentra en estado INACTIVO"
# c7 · 500
HU04_C7 = "Error de comunicación con la base de datos al inhabilitar el material. Por favor reintente más tarde"

# CRUD básico de materiales ----------------------------------------------------------------
# No están en el backlog: son los del CRUD de ejemplo (equivalente al de profesores del dojo).
# El alta (POST /materiales) ya no es del CRUD: la cubre HU-01 con sus propios mensajes.

# 400 · marcadores: [campo]
MATERIAL_CAMPO_INVALIDO = "El campo '[campo]' es obligatorio o no tiene un formato válido."
# 409 · marcadores: [nombre]
MATERIAL_NOMBRE_DUPLICADO = "Ya existe un material con el nombre: [nombre]"
# 500
MATERIAL_ERROR_BASE_DATOS = "Error interno de conexión con la base de datos. Por favor reintente más tarde"


# Mensajes genéricos ----------------------------------------------------------------------
# No están en el backlog: los usa el manejador global de excepciones cuando ningún
# criterio define el texto. Propuesta del equipo; confirmar con el PO.

# 400 · cualquier solicitud que no cumple el contrato y no tiene mensaje propio.
SOLICITUD_INVALIDA = "La solicitud contiene parámetros o un formato no válido. Por favor, verifique e intente nuevamente."
# TT-01 · Autenticación con API key (tarea técnica, no está en el backlog) ------------------
# 401
TT01_SIN_API_KEY = "La solicitud no incluye una API key. Envíe la cabecera 'X-API-Key' e intente nuevamente."
# 401
TT01_API_KEY_INVALIDA = "La API key enviada no es válida. Verifique la clave asignada a su célula e intente nuevamente."
# 403 · marcadores: [NombreConsumidor], [Metodo], [Ruta]
TT01_SIN_PERMISO = "El consumidor '[NombreConsumidor]' no tiene permiso para usar el servicio '[Metodo] [Ruta]'."
# 404 · ruta inexistente.
RUTA_NO_ENCONTRADA = "La ruta solicitada no existe en la API."
# 405 · método HTTP no soportado por la ruta.
METODO_NO_PERMITIDO = "El método HTTP no está permitido en esta ruta."
# 500 · error no controlado (incluye el traceId en la respuesta).
ERROR_INTERNO = "Error interno del servidor. Por favor reintente más tarde"


# Utilidades ----------------------------------------------------------------------------------

_MARCADOR = re.compile(r"\[([^\[\]]+)\]")


def marcadores(plantilla: str) -> list[str]:
    """Nombres de los marcadores de una plantilla, por ejemplo ``["Nombre", "SKU"]``."""
    return _MARCADOR.findall(plantilla)


def formatear(plantilla: str, valores: Mapping[str, object] | None = None, /, **otros: object) -> str:
    """Reemplaza los marcadores ``[Nombre]`` de la plantilla.

    Los valores se pasan como argumentos con nombre o, si el marcador tiene espacios o
    guiones (por ejemplo ``[Lista de Materiales]``), en un diccionario. Lanza
    ``KeyError`` si falta algún valor, para detectar el error en las pruebas.
    """
    datos = {**(valores or {}), **otros}
    faltantes = [m for m in marcadores(plantilla) if m not in datos]
    if faltantes:
        raise KeyError(f"Faltan valores para los marcadores {faltantes}")
    return _MARCADOR.sub(lambda m: str(datos[m.group(1)]), plantilla)

# HU-08 y HU-09. Transiciones de estado de fórmulas.
HU08_SOLICITUD_INVALIDA = "La solicitud contiene parámetros o un formato no válido. Por favor, verifique e intente nuevamente."
HU08_NO_ENCONTRADA = "La fórmula solicitada no fue encontrada en el catálogo."
HU08_ESTADO_INVALIDO = "No es posible descontinuar la fórmula debido a que se encuentra en un estado no permitido."
HU08_ERROR_BD = "Error interno de conexión con la base de datos. Por favor reintente más tarde"

HU09_EXITO = "Solicitud enviada al departamento de patentes exitosamente. Ticket asignado: [ticketEvaluacionId]"
HU09_NO_ENCONTRADA = "La fórmula solicitada con el identificador de búsqueda no existe en el sistema"
HU09_ESTADO_INVALIDO = (
    "La fórmula no se encuentra en estado BORRADOR. El estado actual es '[EstadoActual]' y no permite solicitar evaluación"
)
HU09_MATERIAL_INACTIVO = (
    "No se puede evaluar la fórmula: el material '[NombreMaterial]' está INACTIVO. Debe actualizar los componentes de la mezcla"
)
HU09_ERROR_EXTERNO = "Error de comunicación con el servicio del departamento de patentes. Por favor reintente más tarde"
HU09_ERROR_BD = "Error interno de conexión con la base de datos al solicitar la evaluación de patente. Por favor reintente más tarde"

# HU-10 · recepción del dictamen legal.
HU10_C1 = "Fórmula aprobada legalmente para producción"
HU10_C2 = "Dictamen registrado: Fórmula rechazada por infracción de propiedad intelectual"
HU10_C4_1 = "El campo 'ticketEvaluacionId' es obligatorio para procesar el dictamen legal, por favor, verifícalo e intenta nuevamente"
HU10_C4_2 = "El campo 'resultado' es obligatorio y debe contener un valor válido ('SIN_INFRACCION' o 'INFRACCION')"
HU10_C4_3 = "Si el resultado es 'INFRACCION', el arreglo 'patentesEnConflicto' debe contener al menos un código de patente asociada"
HU10_C4_4 = "Si el resultado es 'SIN_INFRACCION', el arreglo 'patentesEnConflicto' debe enviarse vacío"
HU10_C4_5 = (
    "Cada elemento de 'patentesEnConflicto' debe incluir 'conflictoId' (6 dígitos numéricos) y 'titulo' (máximo 60 caracteres)"
)
HU10_C4_6 = "El arreglo 'patentesEnConflicto' no puede superar los 50 elementos"
HU10_C4_7 = (
    "El campo 'patentesEnConflicto' es obligatorio y debe enviarse como un arreglo (vacío si el resultado es 'SIN_INFRACCION')"
)
HU10_TICKET_INVALIDO = "El campo 'ticketEvaluacionId' debe tener el formato 'tck-NNN'"
HU10_C5 = "La fórmula con ID '[id_formula]' no fue encontrada en el sistema"
HU10_C6_1 = "Conflicto de trámite: La fórmula no se encuentra en estado EVALUANDO_PATENTE para recibir un dictamen"
HU10_C6_2 = "Conflicto de trámite: El ticketEvaluacionId proporcionado no corresponde al trámite activo de la fórmula"
# No está en el backlog: dictamen sin ticket del barrido automático de Patent Sweep (acordado el 2026-12-08).
HU10_BARRIDO_ESTADO = (
    "Conflicto de trámite: Un dictamen sin ticketEvaluacionId solo se acepta para una fórmula en estado APROBADA"
)
HU10_C7 = "Error interno del servidor al procesar el dictamen legal. Por favor reintente más tarde"

HU11_VACIO = "No hay fórmulas en estado APROBADA registradas."
HU11_PAGINA = "El parámetro 'pagina' debe ser un entero mayor o igual a 1."
HU11_TAMANO = "El parámetro 'tamanoPagina' debe ser un entero entre 1 y 100."
HU11_ERROR_BD = (
    "Error interno de comunicación con la base de datos al consultar las fórmulas aprobadas. Por favor, reintente más tarde"
)
