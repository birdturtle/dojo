# Diagnostic source wrappers retain declared object storage without changing the
# pinned source or optimization options. This is not a canonical hash schema.
file(GLOB_RECURSE DOJO_ANCHOR_HEADERS CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/sdk/include/*.h" "${REPO_ROOT}/include/*.h" "${REPO_ROOT}/src/*.h")

function(dojo_diagnostic_anchors target)
    get_target_property(original_sources ${target} SOURCES)
    set(wrapped_sources)
    foreach(source IN LISTS original_sources)
        get_source_file_property(options "${source}" COMPILE_OPTIONS)
        if(target STREQUAL "dojo")
            list(FIND options "${CMAKE_CURRENT_SOURCE_DIR}/src/sim_sections.h" simulation)
            if(simulation EQUAL -1)
                list(APPEND wrapped_sources "${source}")
                continue()
            endif()
        endif()
        file(RELATIVE_PATH generated "${GENERATED_DIR}" "${source}")
        file(RELATIVE_PATH decomp "${REPO_ROOT}" "${source}")
        file(RELATIVE_PATH port "${CMAKE_CURRENT_SOURCE_DIR}" "${source}")
        if(NOT IS_ABSOLUTE "${generated}" AND NOT generated MATCHES "^\\.\\.")
            if(generated MATCHES "^decomp/")
                set(unit "${generated}")
            else()
                set(unit "build/generated/${generated}")
            endif()
        elseif(NOT IS_ABSOLUTE "${decomp}" AND NOT decomp MATCHES "^\\.\\.")
            set(unit "decomp/${decomp}")
        elseif(NOT IS_ABSOLUTE "${port}" AND NOT port MATCHES "^\\.\\.")
            set(unit "dojo/${port}")
        else()
            message(FATAL_ERROR "Cannot assign diagnostic translation-unit identity: ${source}")
        endif()
        string(SHA256 identifier "${unit}")
        set(identifier "dojo_diag_${identifier}")
        set(output "${CMAKE_BINARY_DIR}/diagnostic/${unit}")
        add_custom_command(OUTPUT "${output}"
            COMMAND Python3::Interpreter -I "${CMAKE_CURRENT_SOURCE_DIR}/tools/diagnostic_state_anchors.py"
                --source "${source}" --output "${output}" --commands "${CMAKE_BINARY_DIR}/compile_commands.json"
                --unit "${unit}" --identifier "${identifier}"
            DEPENDS "${source}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/diagnostic_state_anchors.py"
                "${CMAKE_BINARY_DIR}/compile_commands.json"
                ${DOJO_ANCHOR_HEADERS} "${DOJO_TOOLCHAIN}/TOOLCHAIN_VERSION" game_assets
            COMMENT "Preserving diagnostic state objects: ${unit}"
            VERBATIM)
        if(options)
            set_property(SOURCE "${output}" PROPERTY COMPILE_OPTIONS "${options}")
        endif()
        get_source_file_property(definitions "${source}" COMPILE_DEFINITIONS)
        if(definitions)
            set_property(SOURCE "${output}" PROPERTY COMPILE_DEFINITIONS "${definitions}")
        endif()
        list(APPEND wrapped_sources "${output}")
        set_property(GLOBAL APPEND PROPERTY DOJO_DIAGNOSTIC_IDENTIFIERS "${identifier}")
    endforeach()
    set_property(TARGET ${target} PROPERTY SOURCES "${wrapped_sources}")
endfunction()

function(dojo_validate_diagnostic_units)
    get_property(identifiers GLOBAL PROPERTY DOJO_DIAGNOSTIC_IDENTIFIERS)
    set(unique ${identifiers})
    list(REMOVE_DUPLICATES unique)
    list(LENGTH identifiers count)
    list(LENGTH unique unique_count)
    if(NOT count EQUAL unique_count)
        message(FATAL_ERROR "Duplicate diagnostic translation-unit identities")
    endif()
endfunction()
