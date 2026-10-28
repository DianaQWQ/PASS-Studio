read_key_value_config <- function(path, required) {
  if (!file.exists(path)) stop("Config not found: ", path)
  tab <- utils::read.csv(path, check.names = FALSE, stringsAsFactors = FALSE,
                         fileEncoding = "UTF-8-BOM", na.strings = character())
  if (!identical(names(tab), c("key", "value"))) {
    stop("Config must have key,value columns: ", path)
  }
  tab$key <- trimws(tab$key)
  tab$value <- trimws(tab$value)
  if (any(!nzchar(tab$key)) || anyDuplicated(tab$key)) {
    stop("Config keys must be nonempty and unique: ", path)
  }
  missing <- setdiff(required, tab$key)
  if (length(missing)) stop("Missing config keys: ", paste(missing, collapse = ", "))
  module_resolve_values(stats::setNames(tab$value, tab$key))
}

config_number <- function(values, key, lower = -Inf, upper = Inf,
                          inclusive_lower = FALSE, inclusive_upper = TRUE) {
  x <- suppressWarnings(as.numeric(values[[key]]))
  lower_ok <- if (inclusive_lower) x >= lower else x > lower
  upper_ok <- if (inclusive_upper) x <= upper else x < upper
  if (length(x) != 1L || !is.finite(x) || !lower_ok || !upper_ok) {
    stop("Invalid numeric setting ", key, ": ", values[[key]])
  }
  x
}


# Resolve portable-project paths in memory; original manifests keep their bytes.
module_resolve_values <- function(values) {
  path <- Sys.getenv("PROMS_PASS_PATH_MAP", unset = "")
  if (!nzchar(path) || !file.exists(path)) return(values)
  tab <- utils::read.csv(path, stringsAsFactors = FALSE, check.names = FALSE,
                         fileEncoding = "UTF-8-BOM")
  if (!identical(names(tab), c("original", "current"))) stop("Invalid project relocation map")
  tab <- tab[order(-nchar(tab$original)), , drop = FALSE]
  for (j in seq_along(values)) {
    value <- gsub("\\\\", "/", values[[j]])
    if (is.na(value)) next
    for (i in seq_len(nrow(tab))) {
      old <- sub("/+$", "", gsub("\\\\", "/", tab$original[[i]]))
      if (tolower(value) == tolower(old)) { values[[j]] <- tab$current[[i]]; break }
      if (startsWith(tolower(value), paste0(tolower(old), "/"))) {
        values[[j]] <- paste0(sub("/+$", "", gsub("\\\\", "/", tab$current[[i]])),
                              substring(value, nchar(old) + 1L)); break
      }
    }
  }
  values
}

# A single control scales text while font_size = 11 keeps existing plot styles.
config_font_size <- function(values, default = 11) {
  if (!"font_size" %in% names(values)) return(default)
  config_number(values, "font_size", lower = 6, upper = 36,
                inclusive_lower = TRUE)
}

# Shared presentation helpers are loaded beside this config, including tests.
local({
  origin <- tryCatch(sys.frame(1)$ofile, error=function(e) NULL)
  helper <- if (!is.null(origin)) file.path(dirname(origin),'paper_style.R') else file.path(getwd(),'R','paper_style.R')
  if (file.exists(helper)) sys.source(helper,envir=.GlobalEnv)
})
