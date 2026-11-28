# Propuesta de biblioteca para índices semánticos estáticos

## 1. Definición

Se propone una biblioteca ligera para transformar un corpus de documentos en **índices semánticos estáticos y versionados**, mediante conceptos, relaciones tipadas y expansiones textuales validadas.

La biblioteca no busca documentos. Su función termina cuando produce un dataset que otro sistema puede indexar o consultar.

El núcleo de la propuesta es separar tres elementos:

- **Corpus:** documentos y textos originales.
- **Léxico:** conceptos y relaciones semánticas.
- **Vistas:** distintas maneras de utilizar ese corpus y ese léxico.

Un mismo corpus puede generar varias vistas semánticas sin duplicar ni modificar los textos originales.

## 2. Fuera de alcance

La biblioteca no incluye:

- Chunking o segmentación de textos.
- Tokenización.
- Listas invertidas.
- BM25.
- Búsqueda en runtime.
- Ranking de resultados.
- Fuzzy matching.
- Embeddings.
- Modelos neuronales.
- Generación automática de sinónimos.
- Dependencias de un dominio concreto.

Si se necesita dividir un documento en fragmentos, ese proceso debe realizarse antes de entregarlo a la biblioteca. Si se necesita buscar, ese trabajo pertenece al sistema consumidor del índice.

## 3. Problema que resuelve

Dos textos pueden estar relacionados sin significar lo mismo.

Por ejemplo:

- “Restablecer una contraseña”.
- “Recuperar una contraseña olvidada”.
- “Cambiar credenciales”.
- “Iniciar sesión”.

Las dos primeras expresiones pueden ser equivalentes en un contexto concreto. “Cambiar credenciales” es más amplio. “Iniciar sesión” describe otra acción.

Una bolsa plana de sinónimos pierde esas diferencias y puede producir resultados incorrectos. La propuesta sustituye esa bolsa por un grafo de conceptos con relaciones explícitas.

## 4. Modelo de datos

### 4.1 Documento

El documento es la unidad atómica. Se conserva completo.

| Campo | Descripción |
|---|---|
| Identificador | Referencia estable del documento |
| Campos de texto | Título, descripción, contenido u otros campos completos |
| Metadatos | Etiquetas, idioma, tipo, grupo u otros datos |
| Conceptos | Conceptos del léxico asociados al documento |
| Procedencia | Origen del documento o de sus metadatos |

Los campos de texto no se dividen en párrafos, frases ni fragmentos.

### 4.2 Concepto

Un concepto representa una idea o entidad reutilizable.

| Campo | Descripción |
|---|---|
| Identificador | Clave estable |
| Expresión principal | Nombre canónico |
| Alias | Otras expresiones asociadas |
| Contexto | Ámbito donde es válido |
| Procedencia | Origen de la definición |

### 4.3 Relación

Una relación conecta dos conceptos.

| Campo | Descripción |
|---|---|
| Origen | Concepto de partida |
| Destino | Concepto de llegada |
| Tipo | Equivalente, paráfrasis, más amplio, más específico, relacionado, etc. |
| Peso | Fuerza de la relación |
| Contexto | Condiciones de validez |
| Procedencia | Origen de la relación |

La dirección es importante. Si A es más amplio que B, la relación inversa significa que B es más específico que A.

### 4.4 Expansión

Una expansión relaciona un texto original con una expresión o concepto adicional.

| Campo | Descripción |
|---|---|
| Identificador | Clave de la expansión |
| Documento | Documento de origen |
| Campo | Campo concreto, si procede |
| Texto original | Referencia al texto que se expande |
| Destino | Expresión o concepto añadido |
| Tipo | Equivalente, paráfrasis, más amplio, más específico, relacionado |
| Peso | Importancia de la expansión |
| Procedencia | Humana, tesauro, propuesta externa, regla, etc. |
| Estado | Propuesta, aprobada o rechazada |
| Contexto | Ámbito de validez |

El texto original nunca se sobrescribe.

### 4.5 Vista

Una vista es una selección y ponderación de los datos disponibles.

| Parámetro | Descripción |
|---|---|
| Identificador | Nombre de la vista |
| Campos incluidos | Campos que se exportan |
| Relaciones permitidas | Tipos de relación utilizables |
| Pesos | Peso de cada relación |
| Profundidad máxima | Saltos permitidos en el grafo |
| Filtros | Conceptos, idiomas, tipos o metadatos |
| Expansiones aprobadas | Si se incluyen solo expansiones validadas |

Una vista no modifica el corpus. Define cómo se presenta.

## 5. Tipos de relación

### Equivalente

Las expresiones representan lo mismo en el contexto indicado.

Ejemplo:

- “Iniciar sesión”.
- “Entrar en la cuenta”.

Solo debe usarse cuando la sustitución no cambia la intención.

### Paráfrasis

Reformulación que conserva el sentido, pero cambia la redacción.

Ejemplo:

- “Restablecer una contraseña”.
- “Recuperar una contraseña olvidada”.

### Abreviatura o variante terminológica

Formas distintas de referirse a la misma idea.

Ejemplo:

- “Inteligencia artificial”.
- “IA”.

### Más amplio

El concepto de origen contiene al de destino.

Ejemplo:

- “Gestionar credenciales” es más amplio que “restablecer contraseña”.

### Más específico

El concepto de destino es un caso particular del origen.

Ejemplo:

- “Restablecer la contraseña del correo” es más específico que “restablecer contraseña”.

### Relacionado

Existe una asociación, pero no equivalencia.

Ejemplo:

- “Contraseña” está relacionado con “seguridad”.

Una relación relacionada nunca debe tratarse como sinónimo.

## 6. Reglas de construcción

### 6.1 Preservar el original

Cada documento y campo conserva su texto sin cambios. Las expansiones se almacenan en estructuras separadas.

### 6.2 No promover relaciones débiles

Una relación amplia, específica o relacionada no puede convertirse en equivalente. Su peso debe ser menor y su procedencia debe quedar visible.

### 6.3 Usar el camino más fuerte

Si un documento está conectado con otro por varias rutas, se conserva la ruta más corta y de mayor peso. No se suman todos los caminos.

### 6.4 Limitar la profundidad

Por defecto se recomienda un solo salto. Cada salto adicional debe reducir el peso.

### 6.5 Exigir procedencia

Toda expansión debe indicar cómo se obtuvo. Una propuesta automática no debe aprobarse sin revisión.

### 6.6 Validar el contexto

Una equivalencia válida en un dominio puede no ser válida en otro. El contexto debe formar parte de la relación.

### 6.7 Evitar duplicados

No se añaden expansiones idénticas ni relaciones repetidas.

### 6.8 Mantener consistencia inversa

Si se declara que A es más amplio que B, debe existir la relación inversa B → A con tipo más específico.

## 7. Vistas posibles

### Vista literal

Contiene únicamente los documentos y campos originales.

### Vista estricta

Incluye originales y equivalencias validadas.

### Vista ampliada

Incluye originales, equivalencias y paráfrasis.

### Vista conceptual

Incluye además conceptos más amplios, más específicos y relacionados, con pesos reducidos.

### Vista de dominio

Añade terminología, siglas y relaciones propias de un área.

### Vista institucional

Separa conceptos de organizaciones, productos, personas o entidades sin mezclarlos con el contenido principal.

Cada vista se exporta por separado y comparte el mismo manifiesto de origen.

## 8. Pipeline de construcción

### Etapa 1: ingesta

Se leen los documentos desde JSON, CSV, Markdown, una base de datos u otra fuente.

Se asignan identificadores estables y se conservan los textos completos.

### Etapa 2: carga del léxico

Se leen conceptos, alias y relaciones.

Se comprueba la integridad referencial.

### Etapa 3: asociación

Se asocian conceptos a documentos o campos.

La biblioteca guarda la asociación; no tiene por qué inferirla automáticamente.

### Etapa 4: expansiones

Se registran paráfrasis, equivalentes y relaciones adicionales.

Cada expansión queda enlazada a su documento o campo de origen.

### Etapa 5: validación

Se comprueban:

- Conceptos inexistentes.
- Relaciones duplicadas.
- Ciclos.
- Inversas inconsistentes.
- Expansiones sin procedencia.
- Equivalencias sospechosas.
- Conflictos de contexto.
- Documentos o conceptos huérfanos.

Se genera un informe de errores y advertencias.

### Etapa 6: construcción de vistas

Se aplican los filtros, pesos y profundidades de cada perfil.

### Etapa 7: exportación

Se genera un artefacto independiente por vista.

### Etapa 8: auditoría

Se permite consultar:

- Conceptos de un documento.
- Expansiones de un campo.
- Procedencia de una relación.
- Vistas que incluyen una expansión.
- Cambios entre versiones.
- Elementos rechazados o pendientes.

## 9. Formato del artefacto

Cada archivo exportado contiene las siguientes secciones.

### Manifiesto

- Versión del formato.
- Versión del corpus.
- Versión del léxico.
- Vista aplicada.
- Fecha de construcción.
- Hashes de integridad.

### Documentos

- Identificador.
- Textos originales.
- Metadatos exportables.
- Conceptos asociados.

### Conceptos

- Identificador.
- Expresión principal.
- Alias.
- Contexto.
- Documentos asociados.

### Relaciones

- Origen.
- Destino.
- Tipo.
- Peso.
- Contexto.
- Procedencia.

### Expansiones

- Documento de origen.
- Campo de origen.
- Destino.
- Tipo.
- Peso.
- Procedencia.
- Estado de validación.

### Vista

- Relaciones permitidas.
- Pesos.
- Profundidad.
- Filtros.
- Configuración de exportación.

El formato no contiene tokens, postings, chunks ni vectores.

## 10. Implementación técnica

La biblioteca puede dividirse en estos componentes.

### Modelo de datos

Define documentos, campos, conceptos, relaciones, expansiones, vistas y manifiestos.

### Lector de corpus

Convierte fuentes externas en documentos completos.

### Grafo conceptual

Se implementa como una lista de adyacencia. Cada concepto apunta a sus relaciones y cada relación apunta a otro concepto.

Las relaciones inversas se generan a partir de las originales.

### Registro de expansiones

Mantiene una relación entre el documento o campo de origen y el concepto o texto de destino.

### Validador

Recorre el corpus y el grafo para detectar inconsistencias.

### Constructor de vistas

Selecciona y pondera relaciones, expansiones y conceptos según el perfil.

### Exportador

Serializa el dataset. La primera versión puede utilizar JSON comprimido.

### Auditor

Permite inspeccionar procedencia, asociaciones, conflictos y diferencias entre vistas.

### Evaluador

Mide la calidad del dataset semántico, no el rendimiento de un buscador.

## 11. Evaluación

La evaluación debe centrarse en la calidad de los datos preparados.

### Cobertura

- Documentos con conceptos.
- Documentos sin conceptos.
- Conceptos sin documentos.
- Campos sin expansiones.

### Relaciones

- Relaciones inválidas.
- Ciclos.
- Duplicados.
- Inversas inconsistentes.
- Relaciones demasiado amplias.

### Expansiones

- Propuestas aprobadas.
- Propuestas rechazadas.
- Expansiones sin procedencia.
- Conflictos semánticos.
- Duplicados.

### Vistas

- Consistencia entre vistas.
- Elementos descartados.
- Pesos aplicados.
- Diferencias entre perfiles.

La evaluación de recuperación —Recall, MRR o precisión— pertenece al sistema que consume el índice.

## 12. Ejemplo de funcionamiento

Documento:

> “Cómo restablecer una contraseña”

Concepto asociado:

> Restablecer contraseña

Expansiones:

| Destino | Relación | Peso orientativo |
|---|---|---:|
| Recuperar una contraseña olvidada | Paráfrasis | 0,9 |
| Restablecer la clave de acceso | Equivalente | 1,0 |
| Gestionar credenciales | Más amplio | 0,25 |
| Seguridad de la cuenta | Relacionado | 0,15 |

La vista literal solo conserva el documento original.

La vista ampliada añade la paráfrasis y la equivalencia.

La vista conceptual añade también las relaciones amplias y relacionadas, pero con menor peso.

En ningún momento “gestionar credenciales” se convierte en sinónimo de “restablecer contraseña”.

## 13. Plan de implementación

### Primera versión

1. Modelo de documento completo.
2. Carga de corpus.
3. Carga de léxico.
4. Asociación de conceptos.
5. Registro de expansiones.
6. Validación básica.
7. Exportación de vista literal.
8. Exportación de vista ampliada.

### Segunda versión

9. Relaciones amplias y específicas.
10. Grafo con inversas.
11. Vistas conceptuales.
12. Auditoría de procedencia.
13. Evaluación del dataset.

### Tercera versión

14. Adaptadores para otros formatos.
15. Comparación entre versiones.
16. Integración con sistemas externos de indexado.

La primera versión debe demostrar una sola garantía: **puede enriquecer documentos completos con relaciones semánticas sin alterar los textos originales ni confundir tipos de relación**.

## 14. Resultado esperado

La biblioteca produciría índices diferentes sobre un mismo corpus, cada uno con distinto nivel de expansión semántica.

Sería:

- Ligera.
- Offline.
- Determinista.
- Auditable.
- Independiente del buscador.
- Sin embeddings.
- Sin chunking.
- Sin tokenización.
- Sin ranking.

La semántica se aporta en los datos y se utiliza mediante reglas explícitas. La biblioteca solo organiza, valida y exporta ese material.
