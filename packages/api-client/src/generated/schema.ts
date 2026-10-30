/**
 * GENERATED FILE — DO NOT EDIT.
 *
 * Produced by `npm run generate` from the Pydantic models in
 * services/api. Change the Python models, then regenerate.
 */
export interface paths {
    "/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Liveness probe
         * @description What this process is, without touching anything it depends on.
         *
         *     No database and no Redis: a liveness probe that fails when Postgres is
         *     slow tells the platform to restart a service that is working. `/ready`
         *     below is the one that asks those questions.
         *
         *     `version` comes from `build_info` rather than being written out here —
         *     this endpoint used to hard-code the same string that `main.py` already
         *     held, which is two places to edit and one to forget.
         */
        get: operations["health_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/ready": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Readiness probe */
        get: operations["ready_ready_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/groups": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** All groups */
        get: operations["list_groups_v1_admin_groups_get"];
        put?: never;
        /**
         * Create a group
         * @description Create an ordinary Tok-Tok group.
         *
         *     Same table and same service normal users use, so it is a real group the
         *     moment it exists. The members' clients are told through the usual
         *     ``conversation:created`` event — without that they would not join the
         *     room and the first message would not arrive until a reload.
         */
        post: operations["create_group_v1_admin_groups_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/groups/{conversation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One group */
        get: operations["get_group_v1_admin_groups__conversation_id__get"];
        put?: never;
        post?: never;
        /** Archive a group */
        delete: operations["archive_group_v1_admin_groups__conversation_id__delete"];
        options?: never;
        head?: never;
        /** Edit a group */
        patch: operations["update_group_v1_admin_groups__conversation_id__patch"];
        trace?: never;
    };
    "/v1/admin/groups/{conversation_id}/members": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add people to a group */
        post: operations["add_members_v1_admin_groups__conversation_id__members_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/groups/{conversation_id}/members/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Remove somebody from a group */
        delete: operations["remove_member_v1_admin_groups__conversation_id__members__user_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/roles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Roles this deployment knows about
         * @description What the role dropdown should offer.
         *
         *     Served rather than hardcoded in the client so adding a role is a backend
         *     change alone — the dashboard picks it up without being redeployed, and
         *     the two can never disagree about what is assignable.
         */
        get: operations["list_roles_v1_admin_roles_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/stats": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Application statistics */
        get: operations["stats_v1_admin_stats_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/users": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Search and filter accounts
         * @description One search box over name, email, phone and department.
         *
         *     Four fields rather than name alone, because an administrator looking for
         *     somebody has whichever handle they happen to have.
         */
        get: operations["list_users_v1_admin_users_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/users/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One account */
        get: operations["get_user_v1_admin_users__user_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * Edit an account
         * @description Change details, role, department, or whether the account works.
         *
         *     The actor is passed through rather than just their id, because the rules
         *     that matter are about *them*: nobody edits their own role or switches off
         *     their own account, and nobody grants a role above their own.
         */
        patch: operations["update_user_v1_admin_users__user_id__patch"];
        trace?: never;
    };
    "/v1/admin/users/{user_id}/reset-link": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Create a single-use link for somebody to set their own password
         * @description The one to reach for.
         *
         *     The person chooses their own password, so it is never spoken aloud and
         *     never ends up in a chat log. The raw token exists only in this response
         *     and in the URL — the database keeps a hash, so the link cannot be
         *     recovered from a backup.
         */
        post: operations["create_reset_link_v1_admin_users__user_id__reset_link_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/admin/users/{user_id}/temporary-password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Replace somebody's password with one you can pass on
         * @description For when a link cannot be delivered.
         *
         *     Words rather than symbols, because this gets read over a phone. Returned
         *     exactly once: there is no endpoint that can show it again, since what is
         *     stored is an argon2 hash.
         */
        post: operations["issue_temporary_password_v1_admin_users__user_id__temporary_password_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/route": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Work out who a spoken message is for */
        post: operations["route_transcript_v1_ai_route_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/routings/{routing_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Discard a routing without sending */
        post: operations["cancel_routing_v1_ai_routings__routing_id__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/routings/{routing_id}/confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Choose the recipients and send */
        post: operations["confirm_routing_v1_ai_routings__routing_id__confirm_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/routings/{routing_id}/send": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Send a routing the resolver was already sure about */
        post: operations["send_routing_v1_ai_routings__routing_id__send_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/routings/{routing_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Take back a message that sent on its own
         * @description Delete what was just sent, inside the undo window.
         *
         *     Only applies to messages the feature sent on its own. Something the user
         *     confirmed by tapping is theirs, and is deleted the ordinary way.
         */
        post: operations["undo_routing_v1_ai_routings__routing_id__undo_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ai/transcribe": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Turn a recorded utterance into words
         * @description The first stage of the pipeline.
         *
         *     Kept separate from ``/route`` rather than folded into one call, because
         *     the speaker gets to see and correct the words before anything is
         *     resolved — a misheard name should be fixable before it becomes a
         *     delivery rather than after.
         *
         *     What comes back is English, whatever was spoken. The engine is chosen per
         *     language, because whichever adapter hears Telugu best is not necessarily
         *     the one that hears Hindi best.
         *
         *     ``language`` here is the speaker's *app* language, used only to pick an
         *     adapter. It is not asserted to the engine: someone whose app is in English
         *     may still say a sentence in Telugu, and that is the case this product
         *     exists for.
         */
        post: operations["transcribe_v1_ai_transcribe_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Sign in */
        post: operations["login_v1_auth_login_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/logout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Sign out of this device, or everywhere */
        post: operations["logout_v1_auth_logout_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The signed-in account */
        get: operations["me_v1_auth_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/password/change": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Change your own password
         * @description Every session ends, including this one.
         *
         *     Signing back in once is a small price for knowing nothing else is still
         *     holding the account — which is the point of changing a password at all.
         */
        post: operations["change_password_v1_auth_password_change_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/password/forgot": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Ask for a password reset link
         * @description Unauthenticated, and deliberately uninformative.
         *
         *     202 whether or not that address has an account. Answering "no such user"
         *     would turn this into a membership oracle: feed it a list of addresses and
         *     learn which belong to real people here, which is the opening move of both a
         *     credential-stuffing run and a targeted phishing message.
         *
         *     Rate-limited on the sign-in bucket. Without it this is a way to make the
         *     server send mail to an arbitrary address on demand, which is a spam relay
         *     with extra steps even though the body is fixed.
         *
         *     202 rather than 204: something was accepted and may yet happen
         *     asynchronously from the caller's point of view. There is nothing to return.
         */
        post: operations["forgot_password_v1_auth_password_forgot_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/password/reset": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Set a new password using a reset link
         * @description Unauthenticated on purpose — the token is the credential.
         *
         *     Being locked out is the whole reason somebody is here, so requiring a
         *     session would make the endpoint useless. Rate-limited on the same bucket
         *     as sign-in, because a reset token is guessable in exactly the way a
         *     password is.
         *
         *     Every failure says the same thing. Telling apart "no such token" from
         *     "expired" from "already used" would let somebody map which links had
         *     once been real.
         */
        post: operations["reset_password_v1_auth_password_reset_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/refresh": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Exchange a refresh token for a new session */
        post: operations["refresh_v1_auth_refresh_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/auth/register": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create an account */
        post: operations["register_v1_auth_register_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/contacts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Your contacts */
        get: operations["list_contacts_v1_contacts_get"];
        put?: never;
        /** Add someone by their email address */
        post: operations["add_contact_v1_contacts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/contacts/{contact_user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * What you call them
         * @description Set a nickname, or the other things you might say for this person.
         *
         *     The only way to answer a genuine namesake. Two people called Hari with no
         *     surname on record are an unanswerable question every single time it is
         *     asked — the product can rank them, and ranking identical names is a coin
         *     toss — unless the person who knows them has written down what they call
         *     each one.
         *
         *     So this is not a convenience. It is the mechanism, and until now there
         *     was no endpoint for it at all: `Contact.nickname` could be set when a
         *     contact was first added and never afterwards.
         *
         *     Aliases are matched before honorifics are stripped, which is what makes
         *     "Hari anna" work as an answer. `core/resolver.py` normalises away "anna"
         *     when comparing two ordinary names — correctly, because it is a term of
         *     address — and that is exactly the distinguishing word here. An exact hit
         *     on a surface somebody wrote down wins outright; see `resolve`.
         */
        patch: operations["edit_contact_v1_contacts__contact_user_id__patch"];
        trace?: never;
    };
    "/v1/contacts/call-optouts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Numbers never to record
         * @description The whole list, because the decision it feeds is made on the phone.
         *
         *     Whether to show the record prompt and whether to import the native
         *     recorder's file are both decided on the device at the moment of a call,
         *     when a round trip may not be affordable or possible — so the client
         *     caches this list and consults it locally, suffix-tolerant, via the same
         *     matching rule the server's `core/phone.py` defines.
         */
        get: operations["list_call_optouts_v1_contacts_call_optouts_get"];
        put?: never;
        /**
         * Never record calls with this number
         * @description Upsert, not insert: opting out twice is emphasis, not an error.
         *
         *     The label refreshes on conflict — the person may have been renamed in the
         *     phone book since — but the row and its id stay, so nothing referencing it
         *     dangles.
         */
        post: operations["add_call_optout_v1_contacts_call_optouts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/contacts/call-optouts/{optout_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /**
         * Allow recording this number again
         * @description Scoped to the owner in the query, not checked after the load.
         *
         *     Fetch-then-compare is how one person deletes another's row during the
         *     window between the two; a WHERE clause has no window.
         */
        delete: operations["remove_call_optout_v1_contacts_call_optouts__optout_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/contacts/who": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Which of them could this name be
         * @description The people a name might mean, from this person's own address book.
         *
         *     Declared above `POST ""` and far above anything parameterised — `/who`
         *     would otherwise be a perfectly good contact id as far as the router is
         *     concerned. See the note in `modules/obligations/router.py`: that exact
         *     mistake made place reminders silently stop working for two days.
         *
         *     Not a people search, and the distinction is the privacy one that shapes
         *     this whole module. `POST /contacts` matches an email exactly because a
         *     fuzzy search over every account lets anybody enumerate the user base.
         *     This resolves against the people you already share a conversation with,
         *     which is a set you can see anyway.
         */
        get: operations["who_it_could_be_v1_contacts_who_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Your conversations */
        get: operations["list_conversations_v1_conversations_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations/{conversation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One conversation */
        get: operations["get_conversation_v1_conversations__conversation_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations/{conversation_id}/archive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Archive or unarchive, for you only */
        post: operations["set_archived_v1_conversations__conversation_id__archive_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations/{conversation_id}/assist": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Whether Tok-Tok reads this conversation
         * @description Turn commitment reading on or off for one conversation.
         *
         *     `enabled: null` is not "off" — it restores the default for the kind of
         *     conversation this is, which is on for a direct chat and off for a group.
         *     Somebody who switches it off and later changes their mind can get back
         *     to "whatever the product decides" instead of being stuck with a choice
         *     they made once.
         *
         *     The setting belongs to the conversation rather than to the member who
         *     changed it. What is being decided is whether these *messages* are read,
         *     and a per-person version would mean one person's words being read
         *     because somebody else preferred it that way.
         */
        put: operations["set_assist_v1_conversations__conversation_id__assist_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations/{conversation_id}/messages": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** History, or everything missed since a sequence number */
        get: operations["list_messages_v1_conversations__conversation_id__messages_get"];
        put?: never;
        /** Send a message */
        post: operations["send_message_v1_conversations__conversation_id__messages_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations/{conversation_id}/read": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Advance your read position */
        post: operations["mark_read_v1_conversations__conversation_id__read_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/conversations/direct": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Open the conversation with one person, creating it if needed */
        post: operations["open_direct_v1_conversations_direct_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/documents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Documents you have uploaded */
        get: operations["list_documents_v1_documents_get"];
        put?: never;
        /**
         * Upload a document and index it for questions
         * @description Read the file, summarise it, and make it answerable.
         *
         *     Synchronous on purpose. Somebody who has just uploaded a contract is
         *     waiting to ask about it, and handing them back a list with a spinner on
         *     it is a worse answer than the seconds the work actually takes.
         *
         *     A file with no readable text — a scan, most often — comes back with
         *     status `failed` and a sentence saying so, rather than a 4xx. It uploaded
         *     fine; what it cannot do is answer, and the person should be able to see
         *     the thing they sent sitting there with the reason attached.
         *
         *     Images take the same route. A screenshot is read by a vision model into
         *     prose and then chunked, embedded and answered exactly like a PDF — so
         *     "what does this error say?" and "what is the notice period?" are the
         *     same question to everything downstream of the first paragraph.
         */
        post: operations["upload_document_v1_documents_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/documents/{document_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One document */
        get: operations["get_document_v1_documents__document_id__get"];
        put?: never;
        post?: never;
        /** Delete a document and everything read from it */
        delete: operations["delete_document_v1_documents__document_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/documents/{document_id}/ask": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Ask this document a question
         * @description Answer from the document, or say that it does not say.
         *
         *     `found: false` is an ordinary outcome and not an error — most documents
         *     do not answer most questions, and a system that invents something rather
         *     than admit that is worse than useless for the one job this has.
         *
         *     The passages that were searched come back either way, so the person can
         *     see what was looked at instead of taking the answer on trust.
         */
        post: operations["ask_document_v1_documents__document_id__ask_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/documents/{document_id}/questions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * What you have asked this document
         * @description Your own questions about this document, oldest first.
         *
         *     Yours, and nobody else's. Several members of a group can open the same
         *     attachment and ask it different things; the service filters on the
         *     caller's id as well as the document's, so one member's questions never
         *     appear in another's history. That rule is the whole reason this is a
         *     separate table rather than rows hanging off the conversation.
         *
         *     Empty is the ordinary first answer, and means exactly what it says —
         *     nothing has been asked yet. There is no history from before this
         *     endpoint existed, because until then the exchanges were never written
         *     down anywhere.
         */
        get: operations["document_history_v1_documents__document_id__questions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/documents/attachments/{attachment_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Read a file that was sent in a conversation
         * @description Describe or summarise an attachment, and make it answerable.
         *
         *     On demand rather than automatically. Every picture sent in a conversation
         *     would otherwise cost a vision call whether or not anybody wanted one, and
         *     on a chat product most of them nobody does — so this runs when a person
         *     asks for it by name: "Understand this image", "Summarise this document".
         *
         *     ## Why a second request is free
         *
         *     `attachment_id` is unique on `documents`, so an attachment has at most one
         *     reading. In a group several people will tap the same picture, and each
         *     after the first gets the stored analysis: **200** rather than 201, no model
         *     call, no second wording of the same file. The status code is the only
         *     difference, and it is there so a client can tell.
         *
         *     ## Who may
         *
         *     Membership of the conversation the file was sent to, which
         *     `MediaService.readable` enforces before a byte is read. Anybody who can
         *     open the message can read what is in it; nobody else can, including the
         *     person who happens to own the resulting row.
         *
         *     Questions asked afterwards go to `/documents/{id}/ask` and are not stored
         *     anywhere, so one member's questions are not visible to another.
         */
        post: operations["analyse_attachment_v1_documents_attachments__attachment_id__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create a group */
        post: operations["create_group_v1_groups_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups/{conversation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete a group */
        delete: operations["delete_group_v1_groups__conversation_id__delete"];
        options?: never;
        head?: never;
        /** Rename a group */
        patch: operations["rename_group_v1_groups__conversation_id__patch"];
        trace?: never;
    };
    "/v1/groups/{conversation_id}/invites": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create a shareable invite link */
        post: operations["create_invite_v1_groups__conversation_id__invites_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups/{conversation_id}/members": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add people to a group */
        post: operations["add_members_v1_groups__conversation_id__members_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups/{conversation_id}/members/{member_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Remove someone, or leave the group yourself */
        delete: operations["remove_member_v1_groups__conversation_id__members__member_id__delete"];
        options?: never;
        head?: never;
        /** Make someone an admin, or take it away */
        patch: operations["change_role_v1_groups__conversation_id__members__member_id__patch"];
        trace?: never;
    };
    "/v1/groups/{conversation_id}/mute": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Mute, or unmute */
        post: operations["set_muted_v1_groups__conversation_id__mute_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups/{conversation_id}/transfer/{member_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Hand the group over to someone else */
        post: operations["transfer_ownership_v1_groups__conversation_id__transfer__member_id__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups/invites/{invite_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Revoke an invite link */
        delete: operations["revoke_invite_v1_groups_invites__invite_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/groups/join": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Join a group by invite code */
        post: operations["join_by_invite_v1_groups_join_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/languages": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Languages this deployment supports
         * @description Defined in the registry, enabled by configuration.
         *
         *     A language can be defined and switched off, so this returns the
         *     intersection rather than either one alone.
         *
         *     Deliberately unauthenticated: the sign-up form offers a language picker,
         *     and someone choosing how to read the interface has not got an account
         *     yet. Nothing here is private — it is which languages this deployment
         *     speaks.
         */
        get: operations["list_languages_v1_languages_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ledger": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Who owes whom
         * @description Balances and entries in one request.
         *
         *     Both at once because the screen shows both, and a ledger is small: a
         *     person with fifty open debts has a bookkeeping problem rather than a
         *     paging problem. The balances are computed here rather than on the device
         *     because netting is arithmetic on money and the phrasing of a negative
         *     balance — "you owe Hari" versus "Hari owes you" — is the one thing about
         *     it that is easy to get backwards.
         */
        get: operations["read_ledger_v1_ledger_get"];
        put?: never;
        /**
         * Write one down
         * @description By hand, for everything the product did not hear.
         *
         *     Not marked automatic, which is what keeps Undo off it: this person typed
         *     it, and the word for reversing their own typing is delete.
         */
        post: operations["create_entry_v1_ledger_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ledger/{entry_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete one */
        delete: operations["delete_entry_v1_ledger__entry_id__delete"];
        options?: never;
        head?: never;
        /** Correct one */
        patch: operations["update_entry_v1_ledger__entry_id__patch"];
        trace?: never;
    };
    "/v1/ledger/{entry_id}/pay": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Money moved
         * @description A payment, or the whole thing.
         *
         *     One endpoint for "Settle" and for "they gave me five hundred of it",
         *     because settling in full is a payment that happens to cover everything.
         *     Two endpoints would be two places that decide when an entry closes.
         *
         *     The body is optional so that Settle is a tap with nothing attached — the
         *     lesson from `confirm`, which promised that in its docstring and required a
         *     body for months.
         */
        post: operations["pay_entry_v1_ledger__entry_id__pay_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ledger/{entry_id}/reopen": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Not settled after all
         * @description Undo a settlement, keeping the payments.
         *
         *     The payments are facts about money that moved; the state is a summary of
         *     them. Reopening must not throw the facts away.
         */
        post: operations["reopen_entry_v1_ledger__entry_id__reopen_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/ledger/{entry_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * I did not agree to that
         * @description Remove a debt the product recorded on its own.
         *
         *     This is the half that makes automatic money entries defensible. The
         *     notification that announced the entry is the confirmation — "Noted: Hari
         *     owes you ₹2,000 · tap to undo" — and this is what the tap reaches.
         *
         *     Marks it `void` rather than deleting, so a retried job cannot recreate the
         *     entry somebody has just dismissed, and so "what did the assistant get
         *     wrong" stays countable.
         */
        post: operations["undo_entry_v1_ledger__entry_id__undo_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/location/messages/{message_id}/share": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Read the location on a message
         * @description How a thread finds the share for a bubble it is rendering.
         *
         *     Declared before the share-id route so the two cannot be confused by the
         *     path matcher, and kept separate from the message payload so a thread of
         *     two hundred messages does not carry two hundred shares it will not draw.
         */
        get: operations["read_share_for_message_v1_location_messages__message_id__share_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/location/shares": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Share a location into a conversation
         * @description Drop a pin, or start sharing live.
         *
         *     Creates the message too, in the same transaction — see the service for
         *     why those cannot be separate requests. The ordinary `message:new` goes
         *     out through the message path, so a client that knows nothing about
         *     location still sees something arrive in the thread.
         */
        post: operations["start_share_v1_location_shares_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/location/shares/{share_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Read a share and the path so far
         * @description What to draw.
         *
         *     Readable by anyone in the conversation rather than only by the owner —
         *     the whole point is that other people watch it — and gated by the same
         *     membership check the thread itself uses.
         */
        get: operations["read_share_v1_location_shares__share_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/location/shares/{share_id}/points": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Add a position to a live share
         * @description Move the marker.
         *
         *     Called by the phone that is sharing, on its own throttle — see
         *     `shouldPublish` in `sharing.ts`. The server does not rate-limit these
         *     beyond the share's own lifetime: a client publishing too often is a bug
         *     worth seeing rather than one worth hiding, and the share ends on its own
         *     either way.
         */
        post: operations["publish_point_v1_location_shares__share_id__points_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/location/shares/{share_id}/stop": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Stop a live share
         * @description End it now.
         *
         *     Idempotent, because the stop button and an expiry can land in either
         *     order and a second stop is the same answer arriving twice.
         */
        post: operations["stop_share_v1_location_shares__share_id__stop_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/media/attachments/{attachment_id}/url": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** A short-lived link to download a file */
        get: operations["download_url_v1_media_attachments__attachment_id__url_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/media/conversations/{conversation_id}/uploads": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Get a ticket to upload a file straight to storage */
        post: operations["create_upload_ticket_v1_media_conversations__conversation_id__uploads_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/messages/{message_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete a message */
        delete: operations["delete_message_v1_messages__message_id__delete"];
        options?: never;
        head?: never;
        /** Edit a message */
        patch: operations["edit_message_v1_messages__message_id__patch"];
        trace?: never;
    };
    "/v1/messages/{message_id}/speak": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Have a message read aloud */
        post: operations["speak_message_v1_messages__message_id__speak_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/messages/{message_id}/translate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Read a message in your own language */
        post: operations["translate_message_v1_messages__message_id__translate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/notifications/deliveries": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Why recent messages made a sound, or did not
         * @description The log for the signed-in person, newest first.
         *
         *     Scoped to the caller as recipient, which is the only scope that makes
         *     sense: the rows say what reached *them*, and somebody else's delivery
         *     says what reached a phone they do not hold.
         *
         *     `message_id` answers the single question this exists for — "why was that
         *     one silent" — without the caller having to page through a list to find
         *     it.
         */
        get: operations["list_deliveries_v1_notifications_deliveries_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/notifications/devices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * What is registered for push on this account
         * @description Whether a token exists, and when the server last accepted it.
         *
         *     Read-only, and that is the point: the health screen needs to *check*
         *     registration without changing it. The registering `PUT` would also answer
         *     the question, by re-registering — which is a write on a diagnostic screen
         *     and would mask exactly the fault being looked for, a token the server has
         *     pruned.
         *
         *     The token itself is deliberately not returned. It is a bearer-ish string
         *     for one phone's notifications, the screen only needs its age, and
         *     nothing good comes of putting it on a display somebody is about to
         *     screenshot.
         */
        get: operations["list_devices_v1_notifications_devices_get"];
        /**
         * Register this device for push, or refresh what is already registered
         * @description Claim a push token for the signed-in user.
         *
         *     ``PUT`` rather than ``POST`` because it is idempotent and the client calls
         *     it on every launch: a token is not a new resource each time an app starts,
         *     and FCM hands back the same one until something invalidates it. The app has
         *     no way to know whether the server already has it, and should not have to
         *     — so sending it unconditionally has to be free.
         *
         *     The upsert is on ``push_token``, not on ``(user_id, push_token)``. That is
         *     what moves a phone from one account to another when somebody else signs in
         *     on it, instead of leaving two rows and sending the departed user's
         *     reminders to a device they are no longer holding.
         */
        put: operations["register_device_v1_notifications_devices_put"];
        post?: never;
        /**
         * Stop sending push to this device
         * @description Give up a token on sign-out.
         *
         *     A query parameter rather than a body because ``DELETE`` bodies are
         *     optional in HTTP and dropped by enough proxies and client libraries to be
         *     a poor place for the only field that matters.
         *
         *     Deleting a token that is not there is a success, not a 404. The client
         *     calls this while signing out and must not be left holding an error over a
         *     row that is already in the state it asked for — and a 404 would also
         *     confirm to a caller whether an arbitrary token exists.
         */
        delete: operations["unregister_device_v1_notifications_devices_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/notifications/receipts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * This phone received a notification
         * @description Complete the row with what happened at the other end.
         *
         *     ## Why the phone has to tell us
         *
         *     Everything before this point is what the *server* did. Whether a sound
         *     came out of a phone is a fact only the phone has, and the gap between
         *     those two is where this feature spent its worst days: a push the provider
         *     accepted, a channel that existed, and silence in the room.
         *
         *     ## What it cannot cover, said plainly
         *
         *     A notification that arrives while the app is not running executes no
         *     JavaScript, so nothing reports it. Those rows keep a null `received_at`
         *     for ever, and that is honest — reading it as "lost" would mark every
         *     closed-app delivery as a failure, which is most of them and the ones that
         *     work best.
         *
         *     Idempotent, and first report wins: a notification can be delivered and
         *     then tapped, and the interesting instant is the arrival rather than the
         *     attention.
         */
        post: operations["record_receipt_v1_notifications_receipts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * What you owe, or are owed
         * @description `role=mine` is work you are on the hook for; `role=theirs` is work you
         *     are waiting on somebody else for.
         *
         *     Unfiltered by state on purpose — a client showing "completed last week"
         *     next to "overdue" is a reasonable screen, and deciding that for them here
         *     would mean another query parameter to undo it.
         */
        get: operations["list_obligations_v1_obligations_get"];
        put?: never;
        /**
         * Write down a task
         * @description A task somebody typed, with no time and no place.
         *
         *     There was nowhere to put one. The Notes box wrote *reminders*, and a
         *     reminder is built around a moment — so "Call the bank" came back as "When
         *     should I remind you about …?", which is the product asking for something
         *     the person did not have and no longer needs to supply. A recorded "I need
         *     to call the bank" had produced a plain open task all along; this is the
         *     typed half of the same rule.
         *
         *     `auto=False`, deliberately. Nobody was acting on this person's behalf —
         *     they wrote it — so the row gets no "Added: …" line and no undo. "Undo"
         *     on something you just typed is the wrong word for it; Delete is the
         *     right one, and it is already on the row.
         */
        post: operations["write_down_a_task_v1_obligations_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * One obligation, with its history
         * @description The detail view carries the event log.
         *
         *     "Why am I being reminded about this" has to be answerable, and the answer
         *     is the quoted sentence that created it plus every move since.
         */
        get: operations["get_obligation_v1_obligations__obligation_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * Fix what was read wrong
         * @description Edit the task or the deadline.
         *
         *     The model will be wrong sometimes, and this is the cheapest possible
         *     correction — also the best training signal available, since a human has
         *     just said what the right answer was.
         *
         *     `exclude_unset` so clearing a deadline and leaving it alone are different
         *     requests: `{"deadline_at": null}` removes a date the model invented,
         *     while omitting the key keeps whatever is there.
         */
        patch: operations["update_obligation_v1_obligations__obligation_id__patch"];
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Yes, I will do this
         * @description The owner's alone to say.
         *
         *     `complete` is open to either party, because the person waiting often
         *     learns first that a thing was delivered. Accepting is different: it is
         *     consent, and consent recorded on somebody else's behalf is not consent.
         *
         *     Until now this could only be inferred from a chat reply — a model reading
         *     "ok, will do", which is right most of the time. This is what the rest of
         *     the time looks like.
         */
        post: operations["accept_obligation_v1_obligations__obligation_id__accept_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Never mind this one
         * @description Dropped rather than finished — the distinction survives in the state,
         *     so a cancelled task is never counted as work delivered.
         */
        post: operations["cancel_obligation_v1_obligations__obligation_id__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/complete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * It is done
         * @description Either party may say so, and the log records which one did.
         *
         *     For a repeat this ticks off one occurrence and the task stays live, so
         *     the broadcast has to say which of the two happened. A client told
         *     "completed" moves the row to Done, and a ticked-off repeat did not go
         *     there — it is due again next week.
         */
        post: operations["complete_obligation_v1_obligations__obligation_id__complete_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Yes, this is a real task
         * @description Turn a suggestion into something that can remind you.
         *
         *     This is the gate. Everything the agent finds in a recording arrives as a
         *     suggestion and nothing happens to it until this is called — see
         *     `core/obligations.py` for why `suggested` is neither live nor terminal.
         *
         *     Corrections ride along in the same request. "Yes, and remind me when I
         *     get home" is one decision, and splitting it into an edit and a
         *     confirmation would leave a window in which a confirmed task has a trigger
         *     nobody set yet.
         *
         *     Confirming does not start the reminding. It makes the task real; the
         *     trigger decides when it speaks up.
         */
        post: operations["confirm_task_v1_obligations__obligation_id__confirm_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/decline": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * No, I am not going to do this
         * @description Terminal, and deliberately not the same as cancelling.
         *
         *     Cancelled means the reason for the task stopped existing. Declined means
         *     somebody was asked and said no — the work is still undone and nobody is
         *     doing it, which is the one thing the person waiting actually needs to
         *     know. Collapsing the two would lose it.
         */
        post: operations["decline_obligation_v1_obligations__obligation_id__decline_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Take it off the list
         * @description Gone from every view, and never reminds anybody again.
         *
         *     `POST .../delete` rather than `DELETE .../{id}`, which reads oddly and is
         *     deliberate. `DELETE /v1/reminders/{id}` already exists and means
         *     *cancel* — a shape I would not choose now, and one that clients in the
         *     field are calling. Making the two kinds of row use the same verb for the
         *     same act matters more here than matching the method to the noun, because
         *     the Notes list is one list of both and a reader of this code should not
         *     have to remember which half is which.
         *
         *     The row survives: the event log points at it, the uniqueness guard needs
         *     it to refuse a duplicate, and a completed task is a fact about what
         *     somebody did.
         */
        post: operations["delete_obligation_v1_obligations__obligation_id__delete_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/dismiss": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * No, this was not a task
         * @description Throw away a suggestion the agent should not have made.
         *
         *     Not a cancellation and never a completion. The distinction is in the
         *     state, so "what did I finish" and "what did the agent get wrong" remain
         *     different questions — and so a dismissed suggestion can never inflate
         *     somebody's own record of what they got done.
         */
        post: operations["dismiss_task_v1_obligations__obligation_id__dismiss_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/pause": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Hold a repeat
         * @description Stops a repeating task speaking, without losing it.
         *
         *     Distinct from snooze, which is "not now" and expires by itself. This is
         *     "not until I say". The state is untouched — something promised comes
         *     back promised — so there is something to resume to.
         */
        post: operations["pause_obligation_v1_obligations__obligation_id__pause_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/reassign": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Somebody else is doing it
         * @description Closes this one and opens a fresh obligation for the new owner.
         *
         *     Returns the new one, since that is what the caller now cares about.
         *     Rewriting `owner_id` in place would have been less code and would have
         *     quietly erased the fact that the first person was asked, and nudged.
         */
        post: operations["reassign_obligation_v1_obligations__obligation_id__reassign_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/resume": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Start it again
         * @description Picks up at the next real occurrence, not at every missed one.
         *
         *     Somebody who held a daily task for three weeks does not want twenty-one
         *     notifications for agreeing to start it again.
         */
        post: operations["resume_obligation_v1_obligations__obligation_id__resume_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/snooze": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Not right now
         * @description Moves the next reminder and nothing else.
         *
         *     The obligation is unchanged and still owed; somebody simply cannot deal
         *     with it this minute. Silencing it by marking it done would lose the task.
         */
        post: operations["snooze_obligation_v1_obligations__obligation_id__snooze_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/stop-asking": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Never mind, I do not need this
         * @description The asker's way out of an unanswered question.
         *
         *     One of the two exits the chase has — the other is the person replying,
         *     which any message from them does. Without this the only way to end it
         *     would be the person who is ignoring it choosing to stop ignoring it,
         *     which is not an exit at all.
         *
         *     Theirs alone, and the permission check is the point rather than a
         *     formality: letting the awaited person call it off would make the nudging
         *     switchable off by whoever it is aimed at.
         */
        post: operations["stop_asking_v1_obligations__obligation_id__stop_asking_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * No, I did not ask for that
         * @description Reverse a task that appeared on its own.
         *
         *     The other half of acting without asking. The product may create a task
         *     out of something somebody said, which means it may create the wrong one —
         *     and what makes that acceptable is not a better model, it is that being
         *     wrong costs one tap and the person can see the button.
         *
         *     Separate from `dismiss`, which refuses anything that is not a
         *     `suggestion`, because the two guard different things: a suggestion has
         *     never acted, and this has. Both land the row on `dismissed`, which keeps
         *     "what did the assistant get wrong" one countable thing rather than two.
         */
        post: operations["undo_task_v1_obligations__obligation_id__undo_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/{obligation_id}/who": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Which of them did you mean
         * @description The people a shared name might have meant, for a row still asking.
         *
         *     Resolved now rather than when the row was written, which is the whole
         *     reason no shortlist is stored. Between the recording and this request
         *     somebody may have been added to contacts, given an alias, or had their
         *     surname filled in — and any one of those is exactly the thing that turns
         *     an unanswerable question into an obvious one.
         */
        get: operations["who_it_could_be_v1_obligations__obligation_id__who_get"];
        put?: never;
        /**
         * This is who I meant
         * @description Hand the task to the person who was meant.
         *
         *     This is the tap the whole same-name feature exists for. Before it, the
         *     task sits with whoever said the sentence and chases nobody; after it, it
         *     is on the right person's list as something to accept.
         *
         *     Note what it does *not* do: it does not make the task live on their list.
         *     Picking the wrong Hari is still possible — these are two people with one
         *     name — so the hand-over goes through the same consent gate as everything
         *     else, and the cost of picking wrong is one tap on "Not mine" rather than
         *     a task somebody never agreed to.
         */
        post: operations["hand_over_v1_obligations__obligation_id__who_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/clear-done": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Clear everything finished
         * @description Delete every finished task and reminder the Done view is showing.
         *
         *     Declared before `/{obligation_id}/...` so the matcher cannot read
         *     "clear-done" as an obligation id.
         *
         *     Both kinds, because Done is one list of both and a button that cleared
         *     half of it would be worse than no button. Scoped to the same window the
         *     view uses: clearing rows older than that would delete things nobody can
         *     see, which is the one way a "clear what is on screen" button becomes
         *     alarming.
         */
        post: operations["clear_done_v1_obligations_clear_done_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/crossings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * This phone arrived somewhere, or left
         * @description Start chasing whatever was waiting for this door.
         *
         *     Declared before `/{obligation_id}/...` so the path matcher cannot read
         *     "crossings" as an obligation id.
         *
         *     The phone reports a conclusion, not a position. It already decided that a
         *     boundary was crossed — Android's own geofencing decided it, and
         *     `place-fence-task.ts` reported it — and this decides what that means for the person's tasks.
         *     No coordinate is sent, which is what keeps place reminders outside the
         *     consent that location history needs.
         *
         *     Idempotent in the way that matters: a phone that reports the same arrival
         *     twice finds the task already `nagging` the second time, and `triggered`
         *     from `nagging` restarts the episode rather than stacking a second one.
         */
        post: operations["report_crossing_v1_obligations_crossings_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/fences": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Places this phone should watch
         * @description The boundaries worth handing to Android's geofencing.
         *
         *     Declared before `/{obligation_id}` so the matcher cannot read "fences" as
         *     an obligation id.
         *
         *     Computed on the server rather than assembled on the phone, because the
         *     join is tasks-to-places and the phone has the tasks in five separate
         *     lists. It would have to filter on state, filter on trigger, group by
         *     place, and then look each place up — four chances to disagree with the
         *     server about which fences exist, on the one decision where disagreeing
         *     means a reminder that never fires.
         *
         *     An empty list is a normal answer and means "watch nothing": every place
         *     reminder has been done, or none was ever set.
         */
        get: operations["list_fences_v1_obligations_fences_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/obligations/views": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Today, Mine, Theirs, Done
         * @description Four views over two tables, which the reader should not have to know.
         *
         *     Declared above `/{obligation_id}` on purpose: FastAPI matches in
         *     declaration order, and the other way round "views" is a perfectly good
         *     obligation id as far as the router is concerned.
         *
         *     Self-set reminders join Today and Mine. The ones the old assist engine
         *     created do **not** — those have a `source_message_id`, they are the same
         *     commitments the obligation engine now records, and including both would
         *     show one promise twice under two different names. That filter is the
         *     whole reason this merge is safe to ship while the old path is still
         *     writing.
         */
        get: operations["obligation_views_v1_obligations_views_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/places": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Places you have saved
         * @description With a count of the live tasks that fire at each.
         *
         *     The count is on the row rather than fetched per place, because the only
         *     thing that needs it is the delete confirmation and that needs all of them
         *     at once.
         */
        get: operations["list_places_v1_places_get"];
        put?: never;
        /**
         * Save where this phone is
         * @description Home, office, or anything else.
         *
         *     A second home replaces the first: "home" means one place, and two would
         *     make every reminder tied to it ambiguous. Custom places have no limit —
         *     somebody with four chemists needs four.
         */
        post: operations["save_place_v1_places_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/places/{place_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /**
         * Forget a place
         * @description Tasks tied to it survive and lose their trigger.
         *
         *     Deliberately not a cascade — the task is still a real thing somebody
         *     agreed to, it has just lost the door it was waiting at, and
         *     `is_ready_to_confirm` is what reports that.
         */
        delete: operations["forget_place_v1_places__place_id__delete"];
        options?: never;
        head?: never;
        /**
         * Rename or resize a place
         * @description Not move.
         *
         *     Moving a place would silently change what every task tied to it means, and
         *     "my reminder stopped working" is the symptom. Somebody who has moved house
         *     saves a new Home.
         */
        patch: operations["update_place_v1_places__place_id__patch"];
        trace?: never;
    };
    "/v1/places/mentioned": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Yes, that one
         * @description Record which candidate a person picked, and remember it for ever.
         *
         *     The whole candidate rather than an index into the list they were shown:
         *     that list came from a cache which may have been refreshed between the
         *     question and the answer, and an index would then point at a different
         *     place.
         *
         *     Not in the Places screen. A mentioned place belongs to the task that
         *     named it until a second task names it too — see
         *     `PlaceService.for_user`.
         */
        post: operations["confirm_place_v1_places_mentioned_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/places/resolve": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * What does this person mean by this place name?
         * @description A name, and either the answer or the question.
         *
         *     Declared before `/{place_id}` so the matcher cannot read "resolve" as a
         *     place id — the lesson from `/fences`, which answered 404 for everybody
         *     for a week because a literal route sat below a parameterised one.
         *
         *     Three outcomes and the client reads them in order. A `place` means this
         *     person has already chosen for this name and nothing is asked, which is
         *     what makes the confirmation one-time. `candidates` is a choice to put in
         *     front of them. `unavailable` is the geocoder being unreachable, which is
         *     a different thing from there being no such place: one is worth retrying.
         */
        post: operations["resolve_place_v1_places_resolve_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Your recordings */
        get: operations["list_recordings_v1_recordings_get"];
        put?: never;
        /**
         * Start a recording and get somewhere to put the audio
         * @description Create the recording, then hand back a presigned upload.
         *
         *     The row exists before the audio does. A recording that failed to upload
         *     is still something the person made, and showing it as `pending` with a
         *     reason beats it never having existed.
         */
        post: operations["start_recording_v1_recordings_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings/{recording_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One recording, in full */
        get: operations["get_recording_v1_recordings__recording_id__get"];
        put?: never;
        post?: never;
        /** Delete a recording and its audio */
        delete: operations["delete_recording_v1_recordings__recording_id__delete"];
        options?: never;
        head?: never;
        /** Rename a recording */
        patch: operations["rename_recording_v1_recordings__recording_id__patch"];
        trace?: never;
    };
    "/v1/recordings/{recording_id}/attach": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * The audio has landed; read it
         * @description Verify the upload and queue the transcription.
         *
         *     Size and type are read back from storage rather than believed from the
         *     client: what it said it was uploading is not evidence of what it did.
         */
        post: operations["attach_recording_v1_recordings__recording_id__attach_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings/{recording_id}/audio": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * A link to play the audio
         * @description A presigned link rather than the bytes.
         *
         *     The audio goes from storage to the player without touching this API,
         *     which is the same reasoning as the upload.
         */
        get: operations["play_recording_v1_recordings__recording_id__audio_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings/{recording_id}/obligations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * What this recording committed people to
         * @description The action items from this meeting, as tracked obligations.
         *
         *     Deliberately read through the same engine that tracks chat commitments
         *     rather than returning the `action_items` text from the summary. A line in
         *     a summary is a note; an obligation has an owner, a deadline and a state,
         *     and the whole point of Example 2 is that each person named in one meeting
         *     gets tracked independently of the others.
         */
        get: operations["recording_obligations_v1_recordings__recording_id__obligations_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings/{recording_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Read a recording again
         * @description Hand a recording back to the worker.
         *
         *     Covers two states that look different and are not: a reading that failed
         *     for a reason belonging to the provider rather than the audio, and a
         *     recording whose upload landed but whose `attach` never did. In both, the
         *     bytes are in storage and nothing is going to read them.
         *
         *     Storage is what gets asked, not the status column — see the service.
         */
        post: operations["retry_recording_v1_recordings__recording_id__retry_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings/{recording_id}/speakers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Say who each voice in the transcript is
         * @description Who was speaking, and what that changes.
         *
         *     Two things happen here and both have to, which is why they are one
         *     request. The map is saved, so the transcript reads with names instead of
         *     `Speaker 2`. And the tasks already found in this recording are
         *     re-attributed, because they were attributed by the guess this map
         *     replaces — saving the map alone would relabel the transcript and leave
         *     every task belonging to the wrong person, which is a worse state than
         *     before: the screen would now be visibly inconsistent with itself.
         *
         *     Done in the request rather than queued. It is a handful of rows and no
         *     model call, and the person is looking at the result — a roster that
         *     corrects itself a few seconds after they close the sheet is the kind of
         *     thing that reads as a bug.
         *
         *     `moved` and `left_alone` are both returned because the honest answer is
         *     sometimes "three of five": a task somebody has already accepted keeps its
         *     owner, on purpose. See `ObligationEngine.reattribute`.
         */
        put: operations["set_speakers_v1_recordings__recording_id__speakers_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/recordings/{recording_id}/translate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Read it in another language
         * @description The whole reading in another language — transcript included.
         *
         *     The transcript used to be excluded, on the grounds that it is the record
         *     of what was said and a translated one is a different document. That is
         *     true and it was the wrong trade: somebody who does not read Telugu gets
         *     nothing from a Telugu transcript, so the choice was never between the
         *     real words and a translation, it was between a translation and an
         *     unreadable page. The spoken words stay on the recording and the clients
         *     keep them one tap away.
         *
         *     Cached per language on the recording — not per viewer — so nine people
         *     reading one meeting in two languages cost two translations, and
         *     switching back and forth costs nothing after the first look.
         */
        post: operations["translate_recording_v1_recordings__recording_id__translate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Your reminders
         * @description Everything live, plus the same rows split by when they are due.
         *
         *     The split is server-side because "today" is a fact about the user's zone,
         *     and two clients deciding it independently is two chances to disagree
         *     about which day a 11:30 PM reminder belongs to.
         *
         *     `overdue` is separate from `today` so a reminder that rang last week and
         *     was never acknowledged stops being presented as though it were due this
         *     afternoon. It is still live and still actionable — snooze or complete
         *     both work on it — it is simply no longer pretending to be today.
         */
        get: operations["list_reminders_v1_reminders_get"];
        put?: never;
        /** Create a reminder the user has confirmed */
        post: operations["create_reminder_v1_reminders_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders/{reminder_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One reminder */
        get: operations["get_reminder_v1_reminders__reminder_id__get"];
        put?: never;
        post?: never;
        /**
         * Cancel a reminder
         * @description Cancelled, not deleted.
         *
         *     The row stays so the audit trail still resolves — "why did this stop
         *     firing" is answerable, and a cancelled reminder can be told apart from
         *     one that never existed.
         */
        delete: operations["cancel_reminder_v1_reminders__reminder_id__delete"];
        options?: never;
        head?: never;
        /** Edit a reminder */
        patch: operations["update_reminder_v1_reminders__reminder_id__patch"];
        trace?: never;
    };
    "/v1/reminders/{reminder_id}/complete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Mark a reminder as done
         * @description Done with this one.
         *
         *     For a repeating reminder this completes the *instance* and moves to the
         *     next occurrence — the series continues, because ending it is a different
         *     request and the user did not make it.
         */
        post: operations["complete_reminder_v1_reminders__reminder_id__complete_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders/{reminder_id}/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Take it off the list
         * @description Gone from every view, and never fires again.
         *
         *     Distinct from the cancel below, which keeps it visible under Done —
         *     somebody who called a reminder off usually still wants to see that they
         *     did. This is the other thing.
         *
         *     `POST .../delete` for symmetry with the obligation version; see the note
         *     there about why the method does not match the noun.
         */
        post: operations["delete_reminder_v1_reminders__reminder_id__delete_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders/{reminder_id}/pause": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Hold a repeating reminder */
        post: operations["pause_reminder_v1_reminders__reminder_id__pause_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders/{reminder_id}/resume": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start a held reminder again */
        post: operations["resume_reminder_v1_reminders__reminder_id__resume_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders/{reminder_id}/snooze": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Put a reminder off briefly */
        post: operations["snooze_reminder_v1_reminders__reminder_id__snooze_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/reminders/parse": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Work out what a reminder request means, without creating it
         * @description Read the request and say what would happen.
         *
         *     Nothing is written. The user sees the English title and the resolved time
         *     and agrees to it before a row exists — the same confirm-first shape voice
         *     routing uses for recipients, and for the same reason: a reminder at the
         *     wrong time is worse than no reminder.
         *
         *     When the request names an existing reminder and more than one matches,
         *     the matches come back in ``matches`` with ``ambiguous`` set, and no
         *     action is taken. Picking the closest would be a silent guess about which
         *     of the user's reminders to change.
         */
        post: operations["parse_reminder_v1_reminders_parse_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/users/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Another person's profile */
        get: operations["get_user_v1_users__user_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/v1/users/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Your own profile */
        get: operations["get_me_v1_users_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Edit your profile */
        patch: operations["update_me_v1_users_me_patch"];
        trace?: never;
    };
    "/v1/users/me/avatar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Confirm an uploaded avatar */
        put: operations["confirm_avatar_v1_users_me_avatar_put"];
        /** Get a ticket to upload an avatar straight to storage */
        post: operations["create_avatar_upload_v1_users_me_avatar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** ActionItem */
        ActionItem: {
            /**
             * Confidence
             * @default 0
             */
            confidence: number;
            /** Due */
            due?: string | null;
            /** Due At */
            due_at?: string | null;
            /**
             * For Me
             * @default false
             */
            for_me: boolean;
            /**
             * Importance
             * @default normal
             */
            importance: string;
            /** What */
            what: string;
            /** Where */
            where?: string | null;
            /** Who */
            who?: string | null;
        };
        /** AddCallOptoutRequest */
        AddCallOptoutRequest: {
            /** Label */
            label?: string | null;
            /** Number */
            number: string;
        };
        /** AddContactRequest */
        AddContactRequest: {
            /**
             * Email
             * Format: email
             */
            email: string;
            /** Nickname */
            nickname?: string | null;
        };
        /** AddMembersRequest */
        AddMembersRequest: {
            /** Member Ids */
            member_ids: string[];
        };
        /**
         * AdminGroup
         * @description A group, as the dashboard lists it.
         *
         *     ``member_count`` and the member list are here; message contents are not.
         *     An admin manages who is in a room without being handed what was said in
         *     it.
         */
        AdminGroup: {
            /** Avatar Url */
            avatar_url: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Created By Id */
            created_by_id: string | null;
            /** Description */
            description: string | null;
            /** Id */
            id: string;
            /** Last Message At */
            last_message_at: string | null;
            /** Member Count */
            member_count: number;
            /**
             * Members
             * @default []
             */
            members: components["schemas"]["AdminGroupMember"][];
            /** Title */
            title: string;
        };
        /** AdminGroupMember */
        AdminGroupMember: {
            /** Avatar Url */
            avatar_url: string | null;
            /** Department */
            department: string | null;
            /** Display Name */
            display_name: string;
            /**
             * Role
             * @enum {string}
             */
            role: "owner" | "admin" | "member";
            /** User Id */
            user_id: string;
        };
        /** AdminGroupPage */
        AdminGroupPage: {
            /** Groups */
            groups: components["schemas"]["AdminGroup"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /**
         * AdminStats
         * @description The numbers the dashboard opens with.
         */
        AdminStats: {
            /** Active Users */
            active_users: number;
            /** Admins */
            admins: number;
            /** By Department */
            by_department: {
                [key: string]: number;
            };
            /** By Role */
            by_role: {
                [key: string]: number;
            };
            /** Inactive Users */
            inactive_users: number;
            /** Recently Seen */
            recently_seen: number;
            /** Total Conversations */
            total_conversations: number;
            /** Total Groups */
            total_groups: number;
            /** Total Users */
            total_users: number;
        };
        /**
         * AdminUser
         * @description One account, as the dashboard lists it.
         */
        AdminUser: {
            /** Avatar Url */
            avatar_url: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Department */
            department: string | null;
            /** Display Name */
            display_name: string;
            /** Email */
            email: string | null;
            /**
             * Group Count
             * @default 0
             */
            group_count: number;
            /** Id */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Last Seen At */
            last_seen_at: string | null;
            /** Phone */
            phone: string | null;
            /** Preferred Language */
            preferred_language: string;
            /** Role */
            role: string;
            /** Timezone */
            timezone: string;
        };
        /**
         * AdminUserPage
         * @description A page of accounts.
         *
         *     Paged rather than returned whole: an organisation is not a screenful, and
         *     an endpoint that returns every user is one that gets slower every time
         *     somebody joins.
         */
        AdminUserPage: {
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
            /** Users */
            users: components["schemas"]["AdminUser"][];
        };
        /** AnswerOut */
        AnswerOut: {
            /** Answer */
            answer: string;
            /**
             * Asked Back
             * @default
             */
            asked_back: string;
            /** Found */
            found: boolean;
            /**
             * Grounded
             * @default false
             */
            grounded: boolean;
            /** Passages */
            passages: components["schemas"]["Passage"][];
            /** Quotes */
            quotes: string[];
            /**
             * Sources
             * @default []
             */
            sources: components["schemas"]["Source"][];
        };
        /** ArchiveRequest */
        ArchiveRequest: {
            /** Archived */
            archived: boolean;
        };
        /**
         * AskedOut
         * @description One exchange from this person's history with a document.
         *
         *     Not `AnswerOut`. That carries `passages` — the raw chunks retrieval
         *     returned, several kilobytes each — which exist so somebody can check an
         *     answer against them *in the moment*. Replaying a long history would send
         *     the whole document back in pieces to redraw a conversation, so the
         *     stored record keeps the quotes and drops the rest.
         */
        AskedOut: {
            /** Answer */
            answer: string | null;
            /**
             * Asked At
             * Format: date-time
             */
            asked_at: string;
            /** Found */
            found: boolean;
            /**
             * Grounded
             * @default false
             */
            grounded: boolean;
            /** Id */
            id: string;
            /** Question */
            question: string;
            /** Quotes */
            quotes: string[];
            /**
             * Sources
             * @default []
             */
            sources: components["schemas"]["Source"][];
        };
        /** AskRequest */
        AskRequest: {
            /** Question */
            question: string;
        };
        /**
         * AssistMark
         * @description What Tok-Tok noticed in a message, shown under it.
         *
         *     Present only when something was actually found. A message read and
         *     found to contain nothing carries no mark, because a badge saying "no
         *     commitment here" on every line would be worse than no feature at all.
         */
        AssistMark: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "reply_required" | "promise";
            /** Summary */
            summary: string;
        };
        /**
         * AssistSetting
         * @description Turning the reading on or off for one conversation.
         *
         *     `enabled: null` is not "off" — it puts the conversation back on the
         *     default for its kind, which is on for a direct chat and off for a
         *     group. Somebody who turns it off and later changes their mind should
         *     be able to get back to "whatever the product decides" rather than being
         *     stuck with a choice they made once.
         */
        AssistSetting: {
            /** Enabled */
            enabled: boolean | null;
        };
        /** AttachmentOut */
        AttachmentOut: {
            /** Id */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "image" | "audio" | "document";
            /** Meta */
            meta?: {
                [key: string]: unknown;
            };
            /** Mime Type */
            mime_type: string;
            /** Original Filename */
            original_filename: string | null;
            /** Size Bytes */
            size_bytes: number;
        };
        /**
         * AttachmentRef
         * @description What the client names after uploading.
         *
         *     Only the key and the original filename: everything else about the object
         *     is read back from storage, because the client's claims are not evidence.
         */
        AttachmentRef: {
            /** Original Filename */
            original_filename?: string | null;
            /** Storage Key */
            storage_key: string;
        };
        /** AttachRecordingRequest */
        AttachRecordingRequest: {
            /** Duration Ms */
            duration_ms?: number | null;
        };
        /**
         * AuthSession
         * @description What a client receives after registering, signing in, or refreshing.
         */
        AuthSession: {
            /** Access Token */
            access_token: string;
            /** Expires In */
            expires_in: number;
            /** Refresh Token */
            refresh_token?: string | null;
            /**
             * Token Type
             * @default bearer
             * @constant
             */
            token_type: "bearer";
            user: components["schemas"]["UserSummary"];
        };
        /** AvatarUploadRequest */
        AvatarUploadRequest: {
            /** Mime Type */
            mime_type: string;
            /** Size Bytes */
            size_bytes: number;
        };
        /**
         * AvatarUploadTicket
         * @description Everything the client needs to POST the file straight to storage.
         *
         *     The bytes never pass through the API — which matters more on a phone
         *     network than on a desk.
         */
        AvatarUploadTicket: {
            /** Expires In */
            expires_in: number;
            /** Fields */
            fields: {
                [key: string]: string;
            };
            /** Storage Key */
            storage_key: string;
            /** Upload Url */
            upload_url: string;
        };
        /**
         * Balance
         * @description What one person and the reader owe each other, in one currency.
         *
         *     Netted within a currency, because "you owe me 500 and I owe you 200" is
         *     one fact about one relationship and showing it as two rows makes the
         *     reader do the subtraction. Never netted *across* currencies — see the
         *     module docstring.
         */
        Balance: {
            /** Counterparty Id */
            counterparty_id?: string | null;
            /** Counterparty Name */
            counterparty_name: string;
            /** Currency */
            currency: string;
            /** Entries */
            entries: number;
            /** Net Minor */
            net_minor: number;
            /** Summary */
            summary: string;
        };
        /** Body_transcribe_v1_ai_transcribe_post */
        Body_transcribe_v1_ai_transcribe_post: {
            /**
             * Audio
             * @description The recorded utterance.
             */
            audio: string;
            /** Language */
            language?: string | null;
        };
        /** Body_upload_document_v1_documents_post */
        Body_upload_document_v1_documents_post: {
            /**
             * File
             * @description A PDF, text, Markdown or image file.
             */
            file: string;
        };
        /** CallOptoutListResponse */
        CallOptoutListResponse: {
            /** Optouts */
            optouts: components["schemas"]["CallOptoutOut"][];
        };
        /** CallOptoutOut */
        CallOptoutOut: {
            /** Id */
            id: string;
            /** Label */
            label: string | null;
            /** Number */
            number: string;
        };
        /**
         * CandidateOut
         * @description One answer a geocoder gave, for the confirmation card.
         *
         *     `label` is the geocoder's own description — "Manikonda, Rangareddy,
         *     Telangana" — rather than the word somebody said, because the card's whole
         *     job is to tell two Manikondas apart and two identical buttons would not.
         */
        CandidateOut: {
            /** Distance Km */
            distance_km?: number | null;
            /**
             * Kind
             * @default unknown
             */
            kind: string;
            /** Label */
            label: string;
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
        };
        /** ChangePasswordRequest */
        ChangePasswordRequest: {
            /** Current Password */
            current_password: string;
            /** New Password */
            new_password: string;
        };
        /** ChangeRoleRequest */
        ChangeRoleRequest: {
            /** @default member */
            role: components["schemas"]["ConversationRole"];
        };
        /**
         * ClearedResponse
         * @description How many rows a clear-all removed.
         *
         *     A count rather than nothing, so the screen can say "12 cleared" instead
         *     of leaving somebody to infer it from a list that emptied. Zero is a real
         *     answer and worth saying too — it means the view was already empty, which
         *     is different from the button not working.
         */
        ClearedResponse: {
            /** Cleared */
            cleared: number;
        };
        /** ConfirmAvatarRequest */
        ConfirmAvatarRequest: {
            /** Storage Key */
            storage_key: string;
        };
        /**
         * ConfirmPlaceRequest
         * @description "Yes, that Manikonda."
         *
         *     The whole candidate rather than an index into the list: the list came
         *     from a cache that may have been refreshed between the question and the
         *     answer, and an index would then point at a different place.
         */
        ConfirmPlaceRequest: {
            /** Label */
            label: string;
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
            /** Radius M */
            radius_m?: number | null;
            /** Said */
            said: string;
        };
        /** ConfirmRoutingRequest */
        ConfirmRoutingRequest: {
            /** Message Body */
            message_body?: string | null;
            /** Target Ids */
            target_ids: string[];
        };
        /**
         * ConfirmTaskRequest
         * @description Agreeing to a suggestion, with the corrections in the same breath.
         *
         *     Every field optional and the whole body optional at the call site, because
         *     the common confirmation is a tap with nothing attached. The fields are
         *     here for the other common one — "yes, and remind me when I get home" —
         *     which is one decision and should not be two requests.
         */
        ConfirmTaskRequest: {
            /** Deadline At */
            deadline_at?: string | null;
            /** Deadline Text */
            deadline_text?: string | null;
            /** Importance */
            importance?: string | null;
            /** Place Id */
            place_id?: string | null;
            /** Place Text */
            place_text?: string | null;
            /** Task */
            task?: string | null;
            /** Trigger */
            trigger?: string | null;
        };
        /** ContactListResponse */
        ContactListResponse: {
            /** Contacts */
            contacts: components["schemas"]["ContactSummary"][];
        };
        /** ContactSummary */
        ContactSummary: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /** Avatar Url */
            avatar_url: string | null;
            /** Display Name */
            display_name: string;
            /**
             * Full Name
             * @default
             */
            full_name: string;
            /** Interaction Score */
            interaction_score: number;
            /** Nickname */
            nickname: string | null;
            /** Status Text */
            status_text: string | null;
            /** User Id */
            user_id: string;
        };
        /** ConversationListResponse */
        ConversationListResponse: {
            /** Conversations */
            conversations: components["schemas"]["ConversationSummary"][];
        };
        /** ConversationMemberSummary */
        ConversationMemberSummary: {
            /** Avatar Url */
            avatar_url: string | null;
            /** Display Name */
            display_name: string;
            /** Last Read Seq */
            last_read_seq: number;
            /**
             * Role
             * @enum {string}
             */
            role: "owner" | "admin" | "member";
            /** User Id */
            user_id: string;
        };
        /**
         * ConversationRole
         * @enum {string}
         */
        ConversationRole: "owner" | "admin" | "member";
        /** ConversationSummary */
        ConversationSummary: {
            /** Archived */
            archived: boolean;
            /** Assist Enabled */
            assist_enabled: boolean;
            /** Avatar Url */
            avatar_url: string | null;
            /** Id */
            id: string;
            last_message: components["schemas"]["MessagePreview"] | null;
            /** Last Message At */
            last_message_at: string | null;
            /** Last Seq */
            last_seq: number;
            /** Members */
            members: components["schemas"]["ConversationMemberSummary"][];
            /** Muted Until */
            muted_until: string | null;
            /** Title */
            title: string | null;
            /**
             * Type
             * @enum {string}
             */
            type: "direct" | "group";
            /** Unread Count */
            unread_count: number;
        };
        /**
         * CreateEntryRequest
         * @description Writing one down by hand.
         *
         *     `amount` is a string on purpose. A float would be read out of JSON as a
         *     float, and 20.15 is not 20.15 in binary — the one place this product must
         *     not lose a paise is the one a person typed.
         */
        CreateEntryRequest: {
            /** Amount */
            amount: string;
            /** Counterparty Id */
            counterparty_id?: string | null;
            /** Counterparty Name */
            counterparty_name?: string | null;
            /**
             * Currency
             * @default INR
             */
            currency: string;
            /**
             * Direction
             * @enum {string}
             */
            direction: "owed_to_me" | "owed_by_me";
            /** Due At */
            due_at?: string | null;
            /** Due Text */
            due_text?: string | null;
            /** Note */
            note?: string | null;
        };
        /** CreateInviteRequest */
        CreateInviteRequest: {
            /**
             * Expires In Hours
             * @default 168
             */
            expires_in_hours: number | null;
            /** Max Uses */
            max_uses?: number | null;
        };
        /**
         * CreateReminderRequest
         * @description Confirming a preview, or creating one outright.
         *
         *     Deliberately takes the resolved fields rather than a preview id: the user
         *     may have edited the title or the time on the confirmation card, and a
         *     server that re-read a stored preview would quietly discard those edits.
         */
        CreateReminderRequest: {
            /**
             * Due At
             * Format: date-time
             */
            due_at: string;
            /** Heading To */
            heading_to?: string | null;
            /** Language */
            language?: string | null;
            /** Place Id */
            place_id?: string | null;
            recurrence?: components["schemas"]["RecurrenceIn"] | null;
            /**
             * Source
             * @default text
             * @enum {string}
             */
            source: "text" | "voice";
            /** Source Transcript */
            source_transcript?: string | null;
            /** Timezone */
            timezone?: string | null;
            /** Title */
            title: string;
            /** Trigger */
            trigger?: ("arrive" | "leave") | null;
            /**
             * Type
             * @default personal
             * @enum {string}
             */
            type: "personal" | "reply_required" | "follow_up" | "promise" | "deadline" | "meeting" | "task" | "recurring";
        };
        /**
         * CrossingRequest
         * @description A place boundary the phone has already decided was crossed.
         *
         *     Deliberately not a position. The phone holds the hysteresis, the accuracy
         *     gating and the dwell, in Android's own geofencing — and sends the
         *     conclusion rather than the position, so
         *     coordinates never leave the device for this feature. A server deciding
         *     arrivals for itself would need a stream of positions to decide from, which
         *     is the thing location history is opt-in for.
         */
        CrossingRequest: {
            /**
             * Crossing
             * @enum {string}
             */
            crossing: "arrive" | "leave";
            /**
             * Initial
             * @default false
             */
            initial: boolean;
            /** Place Id */
            place_id: string;
        };
        /**
         * CrossingResponse
         * @description What started chasing, so the phone knows whether to say anything.
         *
         *     An empty list is the common answer and is not a failure: most crossings
         *     concern no task at all, and a phone that reported one should hear so
         *     rather than waiting on a timeout.
         */
        CrossingResponse: {
            /**
             * Started
             * @default []
             */
            started: components["schemas"]["ViewItem"][];
        };
        /** DeliveryListResponse */
        DeliveryListResponse: {
            /**
             * Deliveries
             * @default []
             */
            deliveries: components["schemas"]["DeliveryOut"][];
            /**
             * Late After Ms
             * @default 10000
             */
            late_after_ms: number;
        };
        /**
         * DeliveryOut
         * @description One person's path for one message.
         */
        DeliveryOut: {
            /** Addressed */
            addressed: boolean;
            /** Announced */
            announced: boolean;
            /** Category */
            category: string | null;
            /** Client Detail */
            client_detail: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Late */
            late: boolean;
            /** Latency Ms */
            latency_ms: number | null;
            /** Message Id */
            message_id: string;
            /** Push Channel */
            push_channel: string | null;
            /** Push Detail */
            push_detail: string | null;
            /** Push Ok */
            push_ok: boolean | null;
            /** Push Sent At */
            push_sent_at: string | null;
            /** Received At */
            received_at: string | null;
            /** Route */
            route: string;
            /** Speak Detail */
            speak_detail: string | null;
            /** Speak Ok */
            speak_ok: boolean | null;
            /** Speak Sent At */
            speak_sent_at: string | null;
        };
        /** DeviceListResponse */
        DeviceListResponse: {
            /**
             * Devices
             * @default []
             */
            devices: components["schemas"]["DeviceOut"][];
        };
        /** DeviceOut */
        DeviceOut: {
            /** Id */
            id: string;
            /** Last Seen At */
            last_seen_at: string | null;
            /** Platform */
            platform: string;
        };
        /**
         * DocumentDetail
         * @description One specific value the document states.
         */
        DocumentDetail: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "person" | "organisation" | "date" | "amount" | "identifier" | "contact" | "other";
            /** Label */
            label: string;
            /** Value */
            value: string;
        };
        /** DocumentListResponse */
        DocumentListResponse: {
            /** Documents */
            documents: components["schemas"]["DocumentOut"][];
        };
        /** DocumentOut */
        DocumentOut: {
            /** Chunk Count */
            chunk_count: number;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Details
             * @default []
             */
            details: components["schemas"]["DocumentDetail"][];
            /**
             * Details Partial
             * @default false
             */
            details_partial: boolean;
            /** Error */
            error: string | null;
            /** Filename */
            filename: string;
            /** Id */
            id: string;
            /**
             * Key Points
             * @default []
             */
            key_points: string[];
            /** Page Count */
            page_count: number | null;
            product?: components["schemas"]["ProductOut"] | null;
            /** Status */
            status: string;
            /** Summary */
            summary: string | null;
        };
        /** DownloadUrl */
        DownloadUrl: {
            /** Expires In */
            expires_in: number;
            /** Url */
            url: string;
        };
        /**
         * EditContactRequest
         * @description What you call somebody, and what else you might say.
         *
         *     Both optional and told apart by `exclude_unset` at the call site, so
         *     clearing a nickname and leaving it alone are different requests — the
         *     same distinction `UpdateObligationRequest` makes about deadlines, for the
         *     same reason.
         */
        EditContactRequest: {
            /** Aliases */
            aliases?: string[] | null;
            /** Nickname */
            nickname?: string | null;
        };
        /** EditMessageRequest */
        EditMessageRequest: {
            /** Body */
            body: string;
        };
        /** EntryOut */
        EntryOut: {
            /** Amount */
            amount: string;
            /** Amount Minor */
            amount_minor: number;
            /**
             * Auto
             * @default false
             */
            auto: boolean;
            /**
             * Confidence
             * @default 0
             */
            confidence: number;
            /** Counterparty Id */
            counterparty_id?: string | null;
            /** Counterparty Name */
            counterparty_name: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Currency */
            currency: string;
            /**
             * Direction
             * @enum {string}
             */
            direction: "owed_to_me" | "owed_by_me";
            /** Due At */
            due_at?: string | null;
            /** Due Text */
            due_text?: string | null;
            /** Evidence */
            evidence?: string | null;
            /** Id */
            id: string;
            /** Note */
            note?: string | null;
            /** Outstanding */
            outstanding: string;
            /** Outstanding Minor */
            outstanding_minor: number;
            /** Paid Minor */
            paid_minor: number;
            /**
             * Payments
             * @default []
             */
            payments: components["schemas"]["PaymentOut"][];
            /** Settled At */
            settled_at?: string | null;
            /** Source Id */
            source_id?: string | null;
            /** Source Kind */
            source_kind: string;
            /**
             * State
             * @enum {string}
             */
            state: "open" | "settled" | "void";
            /**
             * Undoable
             * @default false
             */
            undoable: boolean;
        };
        /** EntryResponse */
        EntryResponse: {
            entry: components["schemas"]["EntryOut"];
        };
        /**
         * FenceListResponse
         * @description What to watch. An empty list is the normal answer and means stop.
         */
        FenceListResponse: {
            /**
             * Fences
             * @default []
             */
            fences: components["schemas"]["FenceOut"][];
        };
        /**
         * FenceOut
         * @description A circle this phone should watch, because a task is waiting at it.
         *
         *     Sent to the phone so it can hand the boundary to Android's own geofencing,
         *     which does the watching in the OS rather than in this app. Only places
         *     with a live place-triggered task appear: a saved place nobody has tied a
         *     reminder to is a label, not a fence, and registering it would cost battery
         *     for nothing.
         */
        FenceOut: {
            /**
             * Arrive
             * @default false
             */
            arrive: boolean;
            /** Label */
            label: string;
            /** Latitude */
            latitude: number;
            /**
             * Leave
             * @default false
             */
            leave: boolean;
            /** Longitude */
            longitude: number;
            /** Place Id */
            place_id: string;
            /** Radius M */
            radius_m: number;
        };
        /**
         * ForgotPasswordRequest
         * @description "I cannot sign in." The only thing the server needs is where to write.
         *
         *     No password field, deliberately: somebody who knew their password would not
         *     be here, and accepting one would invite a client to send the old one.
         */
        ForgotPasswordRequest: {
            /**
             * Email
             * Format: email
             */
            email: string;
        };
        /** GroupMembersRequest */
        GroupMembersRequest: {
            /** User Ids */
            user_ids: string[];
        };
        /**
         * HandOverRequest
         * @description "That Hari."
         *
         *     `remember` is what stops the product asking twice. Defaulted true because
         *     that is nearly always what somebody means by answering — and false is
         *     there for the genuine one-off: two Haris, and this particular task is for
         *     the one you almost never mean.
         */
        HandOverRequest: {
            /**
             * Remember
             * @default true
             */
            remember: boolean;
            /** User Id */
            user_id: string;
        };
        /** HealthResponse */
        HealthResponse: {
            /**
             * Commit
             * @default unknown
             */
            commit: string;
            /** Environment */
            environment: string;
            /** Service */
            service: string;
            /**
             * Status
             * @constant
             */
            status: "ok";
            /** Version */
            version: string;
        };
        /**
         * HistoryOut
         * @description Everything this person has asked one document, oldest first.
         */
        HistoryOut: {
            /** Exchanges */
            exchanges: components["schemas"]["AskedOut"][];
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /** InviteOut */
        InviteOut: {
            /** Code */
            code: string;
            /** Conversation Id */
            conversation_id: string;
            /** Expires At */
            expires_at: string | null;
            /** Id */
            id: string;
            /** Max Uses */
            max_uses: number | null;
            /** Uses */
            uses: number;
        };
        /** JoinByInviteRequest */
        JoinByInviteRequest: {
            /** Code */
            code: string;
        };
        /** LanguageListResponse */
        LanguageListResponse: {
            /** Default */
            default: string;
            /** Languages */
            languages: components["schemas"]["LanguageOut"][];
        };
        /**
         * LanguageOut
         * @description One language the interface can offer.
         *
         *     The web app renders its picker from this rather than holding its own copy,
         *     so enabling a language is a server-side change and the two cannot drift.
         */
        LanguageOut: {
            /** Name */
            name: string;
            /** Native Name */
            native_name: string;
            /** Rtl */
            rtl: boolean;
            /** Script */
            script: string;
            /** Tag */
            tag: string;
        };
        /**
         * LedgerResponse
         * @description The tab, in one request.
         *
         *     Balances and entries together rather than two endpoints, because the
         *     screen shows both at once and a ledger is small — a person with fifty open
         *     debts has a bookkeeping problem, not a paging problem.
         */
        LedgerResponse: {
            /** Balances */
            balances: components["schemas"]["Balance"][];
            /**
             * Closed
             * @default []
             */
            closed: components["schemas"]["EntryOut"][];
            /** Entries */
            entries: components["schemas"]["EntryOut"][];
        };
        /** LocationPointOut */
        LocationPointOut: {
            /** Accuracy M */
            accuracy_m: number | null;
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
            /**
             * Recorded At
             * Format: date-time
             */
            recorded_at: string;
        };
        /** LoginRequest */
        LoginRequest: {
            /**
             * Email
             * Format: email
             */
            email: string;
            /** Password */
            password: string;
            /**
             * Platform
             * @default web
             * @enum {string}
             */
            platform: "web" | "android" | "ios";
        };
        /** LogoutRequest */
        LogoutRequest: {
            /**
             * All Sessions
             * @default false
             */
            all_sessions: boolean;
            /** Refresh Token */
            refresh_token?: string | null;
        };
        /** MarkReadRequest */
        MarkReadRequest: {
            /** Last Read Seq */
            last_read_seq: number;
        };
        /** MarkReadResponse */
        MarkReadResponse: {
            /** Conversation Id */
            conversation_id: string;
            /** Last Read Seq */
            last_read_seq: number;
        };
        /** MessageOut */
        MessageOut: {
            assist?: components["schemas"]["AssistMark"] | null;
            /** Attachments */
            attachments?: components["schemas"]["AttachmentOut"][];
            /** Body */
            body: string | null;
            /** Category */
            category?: string | null;
            /** Conversation Id */
            conversation_id: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deleted At */
            deleted_at: string | null;
            /** Edited At */
            edited_at: string | null;
            /** Id */
            id: string;
            /** Language */
            language?: string | null;
            /** Meta */
            meta?: {
                [key: string]: unknown;
            };
            /** Original Body */
            original_body?: string | null;
            /** Original Language */
            original_language?: string | null;
            /** Reply To Id */
            reply_to_id: string | null;
            /** Sender Id */
            sender_id: string | null;
            /** Seq */
            seq: number;
            /** Translated Body */
            translated_body?: string | null;
            /**
             * Type
             * @enum {string}
             */
            type: "text" | "voice" | "image" | "file" | "system" | "location";
            voice?: components["schemas"]["VoiceNoteOut"] | null;
        };
        /** MessagePage */
        MessagePage: {
            /** Conversation Last Seq */
            conversation_last_seq: number;
            /** Has More */
            has_more: boolean;
            /** Messages */
            messages: components["schemas"]["MessageOut"][];
        };
        /** MessagePreview */
        MessagePreview: {
            /** Body */
            body: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deleted At */
            deleted_at: string | null;
            /** Id */
            id: string;
            /** Sender Id */
            sender_id: string | null;
            /** Seq */
            seq: number;
            /** Type */
            type: string;
        };
        /**
         * MovedTask
         * @description A task that now belongs to somebody else.
         */
        MovedTask: {
            /** Obligation Id */
            obligation_id: string;
            /** Owner Id */
            owner_id: string;
            /** Previous Owner Id */
            previous_owner_id: string;
            /** Task */
            task: string;
        };
        /** MuteRequest */
        MuteRequest: {
            /** Muted Until */
            muted_until?: string | null;
        };
        /** ObligationEventOut */
        ObligationEventOut: {
            /** Actor */
            actor: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Event */
            event: string;
            /** Evidence */
            evidence: string | null;
            /** From State */
            from_state: string | null;
            /** To State */
            to_state: string;
        };
        /** ObligationListResponse */
        ObligationListResponse: {
            /** Obligations */
            obligations: components["schemas"]["ObligationOut"][];
        };
        /** ObligationOut */
        ObligationOut: {
            /** Accepted At */
            accepted_at: string | null;
            /** Assigner Id */
            assigner_id: string | null;
            /** Assigner Name */
            assigner_name?: string | null;
            /**
             * Auto
             * @default false
             */
            auto: boolean;
            /** Completed At */
            completed_at: string | null;
            /** Confidence */
            confidence: number;
            /** Conversation Id */
            conversation_id: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deadline At */
            deadline_at: string | null;
            /** Deadline Text */
            deadline_text: string | null;
            /**
             * Events
             * @default []
             */
            events: components["schemas"]["ObligationEventOut"][];
            /** Evidence */
            evidence: string | null;
            /** Id */
            id: string;
            /**
             * Importance
             * @default normal
             */
            importance: string;
            /** Kind */
            kind: string;
            /** Next Reminder At */
            next_reminder_at: string | null;
            /** Owner Id */
            owner_id: string;
            /** Owner Name */
            owner_name?: string | null;
            /** Paused At */
            paused_at?: string | null;
            /** Place Id */
            place_id?: string | null;
            /** Place Text */
            place_text?: string | null;
            /** Reminder Count */
            reminder_count: number;
            /** Snoozed Until */
            snoozed_until?: string | null;
            /** Source Id */
            source_id: string;
            /** Source Kind */
            source_kind: string;
            /** State */
            state: string;
            /**
             * State Label
             * @default
             */
            state_label: string;
            /** Task */
            task: string;
            /**
             * Trigger
             * @default none
             */
            trigger: string;
            /**
             * Undoable
             * @default false
             */
            undoable: boolean;
        };
        /**
         * ObligationViewsResponse
         * @description Five lists, not seven, and the fifth is new rather than restored.
         *
         *     Server-computed because `today` is a fact about the reader's timezone, and
         *     two clients deciding it independently is two chances to disagree about
         *     which day an 11:30 PM deadline belongs to. The reminders API already
         *     splits its buckets here for exactly that reason.
         *
         *     `suggested` is always empty now and is kept for the shape. Nothing is
         *     proposed any more: a task about you is created live, and a task about
         *     somebody else is created on their list in `suggested` *state* — which
         *     reaches them in `mine`, as a row reading "From Sharath's recording: …"
         *     with Accept and "Not mine" on it, and reaches the person whose recording
         *     it was in `theirs`. Filing those in a side list is what the old bucket
         *     did, and it is how a question that needs an answer goes a week without
         *     one.
         */
        ObligationViewsResponse: {
            /** Done */
            done: components["schemas"]["ViewItem"][];
            /** Mine */
            mine: components["schemas"]["ViewItem"][];
            /**
             * Suggested
             * @default []
             */
            suggested: components["schemas"]["ViewItem"][];
            /** Theirs */
            theirs: components["schemas"]["ViewItem"][];
            /** Today */
            today: components["schemas"]["ViewItem"][];
        };
        /** OpenDirectRequest */
        OpenDirectRequest: {
            /** User Id */
            user_id: string;
        };
        /** OwnProfile */
        OwnProfile: {
            /** Announce Categories */
            announce_categories?: string[] | null;
            /**
             * Announce Enabled
             * @default true
             */
            announce_enabled: boolean;
            /** Avatar Url */
            avatar_url: string | null;
            /** Default Recording Language */
            default_recording_language?: string | null;
            /** Display Name */
            display_name: string;
            /** Email */
            email: string | null;
            /**
             * First Name
             * @default
             */
            first_name: string;
            /** Id */
            id: string;
            /** Last Name */
            last_name?: string | null;
            /** Name Variants */
            name_variants: string[];
            /** Names Confirmed At */
            names_confirmed_at?: string | null;
            /**
             * Notify Obligations
             * @default true
             */
            notify_obligations: boolean;
            /**
             * Notify Push
             * @default true
             */
            notify_push: boolean;
            /**
             * Obligations Ui
             * @default false
             */
            obligations_ui: boolean;
            /**
             * Open Task Reminders
             * @default after_1h
             */
            open_task_reminders: string;
            /** Phone */
            phone: string | null;
            /** Platform Role */
            platform_role: string;
            /** Preferred Language */
            preferred_language: string;
            /**
             * Quiet End Hour
             * @default 8
             */
            quiet_end_hour: number;
            /**
             * Quiet Hours Enabled
             * @default true
             */
            quiet_hours_enabled: boolean;
            /**
             * Quiet Start Hour
             * @default 21
             */
            quiet_start_hour: number;
            /**
             * Reply Wait
             * @default after_4h
             */
            reply_wait: string;
            /** Status Text */
            status_text: string | null;
            /** Timezone */
            timezone: string;
        };
        /** ParseReminderRequest */
        ParseReminderRequest: {
            /** Language */
            language?: string | null;
            /**
             * Source
             * @default text
             * @enum {string}
             */
            source: "text" | "voice";
            /** Text */
            text: string;
            /** Timezone */
            timezone?: string | null;
        };
        /**
         * Passage
         * @description A piece of the document the search returned.
         *
         *     Sent back whether or not the answer used it, so a person can see what was
         *     looked at. Retrieval is as capable of being wrong as the model is, and an
         *     answer of "it does not say" is much easier to trust — or to doubt — when
         *     you can see which paragraphs were considered.
         */
        Passage: {
            /** Content */
            content: string;
            /** Ordinal */
            ordinal: number;
            /** Page */
            page: number | null;
        };
        /**
         * PasswordResetRequest
         * @description Spend a reset link. Deliberately unauthenticated — the token is the
         *     credential, which is the whole point of being locked out.
         */
        PasswordResetRequest: {
            /** Password */
            password: string;
            /** Token */
            token: string;
        };
        /** PaymentOut */
        PaymentOut: {
            /** Amount */
            amount: string;
            /** Amount Minor */
            amount_minor: number;
            /** Id */
            id: string;
            /** Note */
            note?: string | null;
            /**
             * Paid At
             * Format: date-time
             */
            paid_at: string;
        };
        /**
         * PayRequest
         * @description Money that moved.
         *
         *     `amount` absent means the whole outstanding balance, which is what
         *     "Settle" does. One request shape for both, so settling in full is a part
         *     payment that happens to cover everything — there is no second code path to
         *     keep in step.
         */
        PayRequest: {
            /** Amount */
            amount?: string | null;
            /** Note */
            note?: string | null;
            /** Paid At */
            paid_at?: string | null;
        };
        /** PlaceListResponse */
        PlaceListResponse: {
            /** Places */
            places: components["schemas"]["PlaceOut"][];
        };
        /** PlaceOut */
        PlaceOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: string;
            /** Kind */
            kind: string;
            /** Label */
            label: string;
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
            /** Radius M */
            radius_m: number;
            /**
             * Task Count
             * @default 0
             */
            task_count: number;
        };
        /**
         * PlatformRole
         * @description What someone is in the organisation, and what that lets them do.
         *
         *     One axis, not two. The job roles and the privileged ones share a column
         *     because the admin edits a single "Role" control, and because a second
         *     field would mean two places to look when answering "may this person do
         *     that" — which is how a check gets missed.
         *
         *     Everything below ``ADMIN`` ranks equal: a manager has no more platform
         *     privilege than a developer. The hierarchy here is about *administering
         *     Tok-Tok*, not about seniority at work, and conflating the two would
         *     quietly hand the org chart the keys to the admin dashboard.
         * @enum {string}
         */
        PlatformRole: "user" | "developer" | "employee" | "hr" | "manager" | "admin" | "super_admin";
        /** PlaybackResponse */
        PlaybackResponse: {
            /** Url */
            url: string;
        };
        /**
         * ProductOut
         * @description What a photograph was identified as.
         *
         *     `visible_cues` and `inferred` are kept apart all the way to the screen,
         *     because that split is the honesty in this feature. "Tata Nexon, 2023
         *     facelift" is two claims of different kinds — one read off a badge, one
         *     deduced from a headlamp — and a person deciding whether to trust it
         *     needs to see which is which.
         */
        ProductOut: {
            /**
             * Brand
             * @default
             */
            brand: string;
            /**
             * Category
             * @default
             */
            category: string;
            /**
             * Clarifying Question
             * @default
             */
            clarifying_question: string;
            /**
             * Colour
             * @default
             */
            colour: string;
            /**
             * Confidence
             * @default low
             */
            confidence: string;
            /**
             * Generation
             * @default
             */
            generation: string;
            /**
             * Headline
             * @default
             */
            headline: string;
            /**
             * Inferred
             * @default []
             */
            inferred: string[];
            /**
             * Model
             * @default
             */
            model: string;
            /**
             * Variant
             * @default
             */
            variant: string;
            /**
             * Visible Cues
             * @default []
             */
            visible_cues: string[];
        };
        /**
         * PublicProfile
         * @description What any signed-in user may see about another.
         *
         *     Email is absent on purpose: it is an identifier for signing in, not a
         *     thing other members of a group get to read.
         */
        PublicProfile: {
            /** Avatar Url */
            avatar_url: string | null;
            /** Display Name */
            display_name: string;
            /** Id */
            id: string;
            /** Preferred Language */
            preferred_language: string;
            /** Status Text */
            status_text: string | null;
        };
        /** PublishPointRequest */
        PublishPointRequest: {
            /** Accuracy M */
            accuracy_m?: number | null;
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
            /**
             * Recorded At
             * Format: date-time
             */
            recorded_at: string;
        };
        /** ReadyCheck */
        ReadyCheck: {
            /** Detail */
            detail?: string | null;
            /** Name */
            name: string;
            /** Ok */
            ok: boolean;
        };
        /** ReadyResponse */
        ReadyResponse: {
            /** Checks */
            checks: components["schemas"]["ReadyCheck"][];
            /** Ready */
            ready: boolean;
        };
        /** ReassignRequest */
        ReassignRequest: {
            /** Owner Id */
            owner_id: string;
        };
        /**
         * ReceiptRequest
         * @description What the phone did with a notification.
         */
        ReceiptRequest: {
            /**
             * Age Ms
             * @default 0
             */
            age_ms: number;
            /** Detail */
            detail?: string | null;
            /** Message Id */
            message_id: string;
        };
        /** RecordingListResponse */
        RecordingListResponse: {
            /** Recordings */
            recordings: components["schemas"]["RecordingOut"][];
        };
        /** RecordingOut */
        RecordingOut: {
            /**
             * Action Items
             * @default []
             */
            action_items: components["schemas"]["ActionItem"][];
            /** Contact User Id */
            contact_user_id?: string | null;
            /** Counterparty Text */
            counterparty_text?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Duration Ms */
            duration_ms: number | null;
            /** Error */
            error: string | null;
            /** Id */
            id: string;
            /**
             * Key Points
             * @default []
             */
            key_points: string[];
            /**
             * Kind
             * @enum {string}
             */
            kind: "meeting" | "call";
            /** Language */
            language: string;
            /**
             * Segments
             * @default []
             */
            segments: components["schemas"]["Segment"][];
            /** Size Bytes */
            size_bytes: number | null;
            /**
             * Speakers
             * @default {}
             */
            speakers: {
                [key: string]: components["schemas"]["SpeakerOut"];
            };
            /** Spoken Language */
            spoken_language?: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "transcribing" | "ready" | "failed";
            /** Summary */
            summary?: string | null;
            /** Title */
            title: string;
            /** Transcript */
            transcript?: string | null;
            /**
             * Translations
             * @default {}
             */
            translations: {
                [key: string]: unknown;
            };
        };
        /** RecurrenceIn */
        RecurrenceIn: {
            /** By Monthday */
            by_monthday?: number | null;
            /**
             * By Weekday
             * @default []
             */
            by_weekday: number[];
            /**
             * Freq
             * @enum {string}
             */
            freq: "daily" | "weekly" | "monthly";
            /**
             * Hour
             * @default 9
             */
            hour: number;
            /**
             * Interval
             * @default 1
             */
            interval: number;
            /**
             * Minute
             * @default 0
             */
            minute: number;
        };
        /**
         * RecurrenceOut
         * @description A repeat rule, as the client receives it.
         */
        RecurrenceOut: {
            /** By Monthday */
            by_monthday: number | null;
            /** By Weekday */
            by_weekday: number[];
            /**
             * Freq
             * @enum {string}
             */
            freq: "daily" | "weekly" | "monthly";
            /** Hour */
            hour: number;
            /** Interval */
            interval: number;
            /** Label */
            label: string;
            /** Minute */
            minute: number;
        };
        /** RefreshRequest */
        RefreshRequest: {
            /**
             * Platform
             * @default web
             * @enum {string}
             */
            platform: "web" | "android" | "ios";
            /** Refresh Token */
            refresh_token?: string | null;
        };
        /** RegisterDeviceRequest */
        RegisterDeviceRequest: {
            /**
             * Hide Notification Content
             * @default false
             */
            hide_notification_content: boolean;
            /**
             * Platform
             * @default android
             * @enum {string}
             */
            platform: "web" | "android" | "ios";
            /** Push Token */
            push_token: string;
            /**
             * Rings Natively
             * @default false
             */
            rings_natively: boolean;
            /**
             * Speaks Natively
             * @default false
             */
            speaks_natively: boolean;
        };
        /** RegisterRequest */
        RegisterRequest: {
            /** Department */
            department?: string | null;
            /** Display Name */
            display_name?: string | null;
            /**
             * Email
             * Format: email
             */
            email: string;
            /** First Name */
            first_name?: string | null;
            /** Last Name */
            last_name?: string | null;
            /** Password */
            password: string;
            /** Phone */
            phone?: string | null;
            /**
             * Platform
             * @default web
             * @enum {string}
             */
            platform: "web" | "android" | "ios";
            /**
             * Preferred Language
             * @default en-IN
             */
            preferred_language: string;
            role?: components["schemas"]["PlatformRole"] | null;
        };
        /** ReminderListResponse */
        ReminderListResponse: {
            /**
             * Overdue
             * @default []
             */
            overdue: components["schemas"]["ReminderOut"][];
            /** Reminders */
            reminders: components["schemas"]["ReminderOut"][];
            /** Today */
            today: components["schemas"]["ReminderOut"][];
            /** Upcoming */
            upcoming: components["schemas"]["ReminderOut"][];
        };
        /**
         * ReminderOut
         * @description One reminder.
         */
        ReminderOut: {
            /** Completed At */
            completed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Due At
             * Format: date-time
             */
            due_at: string;
            /** Due Label */
            due_label: string;
            /** Fire Count */
            fire_count: number;
            /** Id */
            id: string;
            /** Language */
            language: string | null;
            /** Last Fired At */
            last_fired_at: string | null;
            recurrence: components["schemas"]["RecurrenceOut"] | null;
            /** Snoozed */
            snoozed: boolean;
            /**
             * Source
             * @enum {string}
             */
            source: "text" | "voice";
            /**
             * Status
             * @enum {string}
             */
            status: "pending" | "completed" | "cancelled" | "paused";
            /** Timezone */
            timezone: string;
            /** Title */
            title: string;
            /**
             * Type
             * @enum {string}
             */
            type: "personal" | "reply_required" | "follow_up" | "promise" | "deadline" | "meeting" | "task" | "recurring";
        };
        /**
         * ReminderPreview
         * @description What we understood — and nothing written down yet.
         *
         *     This endpoint never creates anything. The whole feature rests on the user
         *     seeing the English title and the resolved time and agreeing to it before a
         *     row exists, which is the same shape voice routing uses for recipients.
         */
        ReminderPreview: {
            /**
             * Action
             * @enum {string}
             */
            action: "create" | "create_task" | "list_today" | "list_upcoming" | "cancel" | "reschedule" | "snooze" | "complete" | "pause" | "resume" | "unknown";
            /**
             * Ambiguous
             * @default false
             */
            ambiguous: boolean;
            /**
             * Destination Known
             * @default true
             */
            destination_known: boolean;
            /** Due At */
            due_at: string | null;
            /** Due Label */
            due_label: string;
            /**
             * Heading To
             * @default
             */
            heading_to: string;
            /**
             * Matches
             * @default []
             */
            matches: components["schemas"]["ReminderOut"][];
            /** Needs Clarification */
            needs_clarification: boolean;
            /**
             * Place Text
             * @default
             */
            place_text: string;
            /** Question */
            question: string;
            /**
             * Reason
             * @default
             */
            reason: string;
            recurrence: components["schemas"]["RecurrenceOut"] | null;
            /** Snooze Minutes */
            snooze_minutes?: number | null;
            /** Timezone */
            timezone: string;
            /** Title */
            title: string;
        };
        /** RenameGroupRequest */
        RenameGroupRequest: {
            /** Title */
            title: string;
        };
        /** RenameRecordingRequest */
        RenameRecordingRequest: {
            /** Title */
            title: string;
        };
        /**
         * ResetLink
         * @description A single-use link the person opens to choose their own password.
         */
        ResetLink: {
            /**
             * Advice
             * @default Single use. Anyone holding this link can set the password.
             */
            advice: string;
            /**
             * Expires At
             * Format: date-time
             */
            expires_at: string;
            /** Token */
            token: string;
            /** Url */
            url: string;
        };
        /** ResolvePlaceRequest */
        ResolvePlaceRequest: {
            /** Latitude */
            latitude?: number | null;
            /** Longitude */
            longitude?: number | null;
            /** Said */
            said: string;
        };
        /**
         * ResolvePlaceResponse
         * @description The answer, the question, or the reason there is neither.
         */
        ResolvePlaceResponse: {
            /**
             * Candidates
             * @default []
             */
            candidates: components["schemas"]["CandidateOut"][];
            place?: components["schemas"]["PlaceOut"] | null;
            /** Said */
            said: string;
            /** Unavailable */
            unavailable?: string | null;
            /**
             * Wording
             * @default when you are near
             */
            wording: string;
        };
        /** RouteTranscriptRequest */
        RouteTranscriptRequest: {
            /** Language */
            language?: string | null;
            /** Source Attachment Id */
            source_attachment_id?: string | null;
            /** Transcript */
            transcript: string;
        };
        /**
         * RoutingCandidateOut
         * @description One possible recipient, with the evidence behind it.
         *
         *     The per-signal breakdown is sent to the client so the interface can say
         *     *why* it thinks this, and so a disputed delivery can be explained rather
         *     than argued about.
         */
        RoutingCandidateOut: {
            /** Confidence */
            confidence: number;
            /** Display Name */
            display_name: string;
            /** Full Name */
            full_name: string;
            /** Signals */
            signals: {
                [key: string]: number;
            };
            /** Target Id */
            target_id: string;
            /**
             * Target Type
             * @enum {string}
             */
            target_type: "user" | "group";
        };
        /** RoutingDelivery */
        RoutingDelivery: {
            /** Auto Sent */
            auto_sent: boolean;
            /** Conversation Ids */
            conversation_ids: string[];
            /** Message Ids */
            message_ids: string[];
            /** Routing Id */
            routing_id: string;
            /** Undo Seconds */
            undo_seconds: number;
        };
        /** RoutingOut */
        RoutingOut: {
            /** Id */
            id: string;
            /** Intent */
            intent: string;
            /** Language */
            language: string;
            /** Message Body */
            message_body: string;
            /** Requires Confirmation */
            requires_confirmation: boolean;
            /** Status */
            status: string;
            /** Targets */
            targets: components["schemas"]["RoutingTargetOut"][];
            /** Transcript */
            transcript: string;
            /** Undo Seconds */
            undo_seconds: number;
        };
        /**
         * RoutingTargetOut
         * @description One name the speaker said, and who it might be.
         */
        RoutingTargetOut: {
            /** Candidates */
            candidates: components["schemas"]["RoutingCandidateOut"][];
            /**
             * Decision
             * @enum {string}
             */
            decision: "confident" | "ambiguous" | "unresolved";
            /** Reason */
            reason: string;
            /** Spoken */
            spoken: string;
        };
        /**
         * SavePlaceRequest
         * @description Save where the phone is now, under a name.
         *
         *     The coordinate comes from the client because the server has no other way
         *     to know it — and this is the one endpoint in the location feature that
         *     stores one, which is why `places` is its own module with its own consent
         *     rather than a corner of the sharing one.
         */
        SavePlaceRequest: {
            /**
             * Kind
             * @default custom
             * @enum {string}
             */
            kind: "home" | "office" | "custom";
            /** Label */
            label: string;
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
            /**
             * Radius M
             * @default 150
             */
            radius_m: number;
        };
        /**
         * Segment
         * @description One speaker's turn. Empty fields where the shape was not recognised.
         */
        Segment: {
            /** Speaker */
            speaker: string;
            /** Start */
            start: string;
            /** Text */
            text: string;
        };
        /** SendMessageRequest */
        SendMessageRequest: {
            /** Attachments */
            attachments?: components["schemas"]["AttachmentRef"][];
            /** Body */
            body?: string | null;
            /** Id */
            id?: string | null;
            /** Reply To Id */
            reply_to_id?: string | null;
            /**
             * Type
             * @default text
             * @enum {string}
             */
            type: "text" | "image" | "file" | "voice";
            voice?: components["schemas"]["VoiceNoteInput"] | null;
        };
        /**
         * SetSpeakersRequest
         * @description The whole map, not a patch of it.
         *
         *     Sent complete because that is how the screen holds it — a sheet with
         *     every voice in the recording listed — and because a partial update has no
         *     way to express "I was wrong about Speaker 2, clear it" that is not a
         *     second convention. An absent label is a cleared one.
         */
        SetSpeakersRequest: {
            /** Speakers */
            speakers: {
                [key: string]: components["schemas"]["SpeakerIn"];
            };
        };
        /** SetSpeakersResponse */
        SetSpeakersResponse: {
            /**
             * Left Alone
             * @default 0
             */
            left_alone: number;
            /**
             * Moved
             * @default []
             */
            moved: components["schemas"]["MovedTask"][];
            recording: components["schemas"]["RecordingOut"];
        };
        /** ShareOut */
        ShareOut: {
            /** Conversation Id */
            conversation_id: string;
            /** End Reason */
            end_reason: ("stopped" | "expired" | "permission_lost" | "signed_out") | null;
            /** Ended At */
            ended_at: string | null;
            /** Expires At */
            expires_at: string | null;
            /** Id */
            id: string;
            /** Is Live */
            is_live: boolean;
            /**
             * Kind
             * @enum {string}
             */
            kind: "pin" | "live";
            latest: components["schemas"]["LocationPointOut"] | null;
            /** Message Id */
            message_id: string;
            /** User Id */
            user_id: string;
        };
        /**
         * ShareTrackOut
         * @description The path so far, oldest first.
         *
         *     Capped, and the cap is visible: a share that has been running for eight
         *     hours has thousands of points and no map needs them all. The client draws
         *     what it is given.
         */
        ShareTrackOut: {
            /** Points */
            points: components["schemas"]["LocationPointOut"][];
            share: components["schemas"]["ShareOut"];
            /** Truncated */
            truncated: boolean;
        };
        /** SnoozeReminderRequest */
        SnoozeReminderRequest: {
            /**
             * Minutes
             * @default 10
             */
            minutes: number;
        };
        /** SnoozeRequest */
        SnoozeRequest: {
            /** Minutes */
            minutes: number;
        };
        /**
         * Source
         * @description A page a grounded answer was drawn from.
         */
        Source: {
            /** Title */
            title: string;
            /** Uri */
            uri: string;
        };
        /**
         * SpeakerIn
         * @description One voice, as the app says it.
         */
        SpeakerIn: {
            /** Name */
            name?: string | null;
            /** User Id */
            user_id?: string | null;
        };
        /**
         * SpeakerOut
         * @description Who one of the transcript's voices belongs to.
         *
         *     Both halves travel. `user_id` is what attribution runs on and `name` is
         *     what the transcript prints, and they are kept separately because a voice
         *     can have one without the other: somebody who is not in the app has only a
         *     name, and a person picked from the owner's contacts may have a name the
         *     owner has since changed.
         */
        SpeakerOut: {
            /**
             * Is Me
             * @default false
             */
            is_me: boolean;
            /** Name */
            name?: string | null;
            /** User Id */
            user_id?: string | null;
        };
        /** SpeakRequest */
        SpeakRequest: {
            /** Target Language */
            target_language?: string | null;
            /**
             * Translate First
             * @default true
             */
            translate_first: boolean;
        };
        /** SpokenMessage */
        SpokenMessage: {
            /** Available */
            available: boolean;
            /** Cached */
            cached: boolean;
            /** Duration Ms */
            duration_ms: number;
            /** Language */
            language: string;
            /** Message Id */
            message_id: string;
            /** Provider */
            provider: string;
            /** Url */
            url: string | null;
        };
        /** StartRecordingRequest */
        StartRecordingRequest: {
            /** Contact User Id */
            contact_user_id?: string | null;
            /** Counterparty Text */
            counterparty_text?: string | null;
            /**
             * Kind
             * @default meeting
             * @enum {string}
             */
            kind: "meeting" | "call";
            /**
             * Language
             * @default en-IN
             */
            language: string;
            /** Mime Type */
            mime_type: string;
            /** Size Bytes */
            size_bytes: number;
            /** Title */
            title?: string | null;
        };
        /** StartRecordingResponse */
        StartRecordingResponse: {
            /** Expires In */
            expires_in: number;
            /** Fields */
            fields: {
                [key: string]: string;
            };
            recording: components["schemas"]["RecordingOut"];
            /** Storage Key */
            storage_key: string;
            /** Upload Url */
            upload_url: string;
        };
        /** StartShareRequest */
        StartShareRequest: {
            /** Accuracy M */
            accuracy_m?: number | null;
            /** Conversation Id */
            conversation_id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "pin" | "live";
            /** Latitude */
            latitude: number;
            /** Longitude */
            longitude: number;
            /** Message Id */
            message_id?: string | null;
            /** Minutes */
            minutes?: (15 | 60 | 480) | null;
        };
        /** StopShareRequest */
        StopShareRequest: {
            /**
             * Reason
             * @default stopped
             * @enum {string}
             */
            reason: "stopped" | "permission_lost" | "signed_out";
        };
        /**
         * TemporaryPassword
         * @description Shown once, and only in this response.
         *
         *     Passwords are stored as argon2 hashes, so there is no endpoint that can
         *     show it again. If the administrator loses it, they issue another.
         */
        TemporaryPassword: {
            /**
             * Advice
             * @default Pass this on, and ask them to change it after signing in.
             */
            advice: string;
            /** Password */
            password: string;
            /** Sessions Revoked */
            sessions_revoked: number;
        };
        /** CreateGroupRequest */
        toktok__modules__admin__schemas__CreateGroupRequest: {
            /** Avatar Url */
            avatar_url?: string | null;
            /** Description */
            description?: string | null;
            /**
             * Member Ids
             * @default []
             */
            member_ids: string[];
            /** Title */
            title: string;
        };
        /**
         * PersonItCouldBe
         * @description One of the people a name might have meant.
         */
        toktok__modules__contacts__router__PersonItCouldBe: {
            /** Confidence */
            confidence: number;
            /** Display Name */
            display_name: string;
            /** Full Name */
            full_name: string;
            /** Known As */
            known_as?: string | null;
            /** User Id */
            user_id: string;
        };
        /** WhoItCouldBeResponse */
        toktok__modules__contacts__router__WhoItCouldBeResponse: {
            /**
             * People
             * @default []
             */
            people: components["schemas"]["toktok__modules__contacts__router__PersonItCouldBe"][];
            /** Reason */
            reason: string;
            /** Said */
            said: string;
        };
        /** CreateGroupRequest */
        toktok__modules__conversations__group_router__CreateGroupRequest: {
            /** Member Ids */
            member_ids?: string[];
            /** Title */
            title: string;
        };
        /**
         * PersonItCouldBe
         * @description One of the people a shared name might have meant.
         */
        toktok__modules__obligations__schemas__PersonItCouldBe: {
            /** Confidence */
            confidence: number;
            /** Display Name */
            display_name: string;
            /** Full Name */
            full_name: string;
            /** Known As */
            known_as?: string | null;
            /** User Id */
            user_id: string;
        };
        /**
         * WhoItCouldBeResponse
         * @description "Which Hari?", with everything needed to answer it.
         */
        toktok__modules__obligations__schemas__WhoItCouldBeResponse: {
            /**
             * People
             * @default []
             */
            people: components["schemas"]["toktok__modules__obligations__schemas__PersonItCouldBe"][];
            /** Reason */
            reason: string;
            /** Said */
            said: string;
        };
        /**
         * TranscriptOut
         * @description What was said, in English.
         *
         *     This response is English-only by construction. ``text`` is the English
         *     meaning of the utterance whatever language it was spoken in, and the
         *     regional-language words are not a field here — not hidden, not optional,
         *     simply absent. A client cannot display what it was never sent.
         *
         *     ``stub`` is part of the contract rather than an implementation detail:
         *     with no engine configured the pipeline still runs end to end, and the
         *     interface has to be able to say "type what you said" instead of showing
         *     placeholder text as though it were heard speech.
         */
        TranscriptOut: {
            /** Confidence */
            confidence: number;
            /** Duration Ms */
            duration_ms: number;
            /** Language */
            language: string;
            /** Language Name */
            language_name: string;
            /** Provider */
            provider: string;
            /** Stub */
            stub: boolean;
            /** Text */
            text: string;
        };
        /** TranslatedMessage */
        TranslatedMessage: {
            /** Cached */
            cached: boolean;
            /** Language */
            language: string;
            /** Message Id */
            message_id: string;
            /** Provider */
            provider: string;
            /** Source Language */
            source_language: string | null;
            /** Text */
            text: string;
            /** Translated */
            translated: boolean;
        };
        /** TranslateRecordingRequest */
        TranslateRecordingRequest: {
            /** Language */
            language: string;
        };
        /** TranslateRequest */
        TranslateRequest: {
            /** Target Language */
            target_language?: string | null;
        };
        /**
         * TypedTaskRequest
         * @description A task somebody wrote down themselves.
         *
         *     No `deadline_at` and no trigger. Those exist on the row and are set from
         *     it afterwards — a typed task with a time is a *reminder* and goes through
         *     `/v1/reminders`, which is built around having a moment. This is the other
         *     shape: "call the bank", with no when and no where.
         *
         *     It is not silent. An open task starts asking after the delay on the
         *     account and then keeps asking until it is done — see
         *     `obligations.OPEN_TASK_CHOICES`.
         */
        TypedTaskRequest: {
            /** Importance */
            importance?: string | null;
            /** Task */
            task: string;
        };
        /**
         * UpdateEntryRequest
         * @description Correcting one. Every field optional, so fixing the amount cannot blank
         *     the note.
         */
        UpdateEntryRequest: {
            /** Amount */
            amount?: string | null;
            /** Counterparty Id */
            counterparty_id?: string | null;
            /** Counterparty Name */
            counterparty_name?: string | null;
            /** Currency */
            currency?: string | null;
            /** Direction */
            direction?: ("owed_to_me" | "owed_by_me") | null;
            /** Due At */
            due_at?: string | null;
            /** Due Text */
            due_text?: string | null;
            /** Note */
            note?: string | null;
        };
        /** UpdateGroupRequest */
        UpdateGroupRequest: {
            /** Avatar Url */
            avatar_url?: string | null;
            /** Description */
            description?: string | null;
            /** Title */
            title?: string | null;
        };
        /**
         * UpdateObligationRequest
         * @description Correcting what the model read.
         *
         *     Every field optional: a PATCH that fixes the deadline must not blank the
         *     task. Setting `deadline_at` to null is how a wrongly-invented deadline is
         *     removed, which is why the unset case and the null case are told apart by
         *     `exclude_unset` at the call site rather than by treating null as absent.
         */
        UpdateObligationRequest: {
            /** Deadline At */
            deadline_at?: string | null;
            /** Deadline Text */
            deadline_text?: string | null;
            /** Importance */
            importance?: string | null;
            /** Place Id */
            place_id?: string | null;
            /** Place Text */
            place_text?: string | null;
            /** Task */
            task?: string | null;
            /** Trigger */
            trigger?: string | null;
        };
        /**
         * UpdatePlaceRequest
         * @description Rename it, or widen it. Not move it.
         *
         *     Moving a place would silently change what every task tied to it means,
         *     and "my reminder stopped working" is the symptom. Somebody who has moved
         *     house saves a new Home.
         */
        UpdatePlaceRequest: {
            /** Label */
            label?: string | null;
            /** Radius M */
            radius_m?: number | null;
        };
        /** UpdateProfileRequest */
        UpdateProfileRequest: {
            /** Announce Categories */
            announce_categories?: string[] | null;
            /** Announce Enabled */
            announce_enabled?: boolean | null;
            /** Default Recording Language */
            default_recording_language?: string | null;
            /** Display Name */
            display_name?: string | null;
            /** First Name */
            first_name?: string | null;
            /** Last Name */
            last_name?: string | null;
            /** Name Variants */
            name_variants?: string[] | null;
            /** Notify Obligations */
            notify_obligations?: boolean | null;
            /** Notify Push */
            notify_push?: boolean | null;
            /** Open Task Reminders */
            open_task_reminders?: ("immediately" | "after_1h" | "after_4h" | "when_i_ask") | null;
            /** Preferred Language */
            preferred_language?: string | null;
            /** Quiet End Hour */
            quiet_end_hour?: number | null;
            /** Quiet Hours Enabled */
            quiet_hours_enabled?: boolean | null;
            /** Quiet Start Hour */
            quiet_start_hour?: number | null;
            /** Reply Wait */
            reply_wait?: ("immediately" | "after_1h" | "after_4h" | "when_i_ask") | null;
            /** Status Text */
            status_text?: string | null;
            /** Timezone */
            timezone?: string | null;
        };
        /**
         * UpdateReminderRequest
         * @description Every field optional: editing the time must not blank the title.
         */
        UpdateReminderRequest: {
            /**
             * Clear Recurrence
             * @default false
             */
            clear_recurrence: boolean;
            /** Due At */
            due_at?: string | null;
            recurrence?: components["schemas"]["RecurrenceIn"] | null;
            /** Timezone */
            timezone?: string | null;
            /** Title */
            title?: string | null;
        };
        /**
         * UpdateUserRequest
         * @description Every field optional: editing a department must not blank a phone.
         */
        UpdateUserRequest: {
            /** Department */
            department?: string | null;
            /** Display Name */
            display_name?: string | null;
            /** Email */
            email?: string | null;
            /** Is Active */
            is_active?: boolean | null;
            /** Phone */
            phone?: string | null;
            role?: components["schemas"]["PlatformRole"] | null;
        };
        /**
         * UploadTicket
         * @description Everything the client needs to POST the file straight to storage.
         */
        UploadTicket: {
            /** Expires In */
            expires_in: number;
            /** Fields */
            fields: {
                [key: string]: string;
            };
            /**
             * Kind
             * @enum {string}
             */
            kind: "image" | "audio" | "document";
            /** Storage Key */
            storage_key: string;
            /** Upload Url */
            upload_url: string;
        };
        /** UploadTicketRequest */
        UploadTicketRequest: {
            /** Mime Type */
            mime_type: string;
            /** Size Bytes */
            size_bytes: number;
        };
        /** UserSummary */
        UserSummary: {
            /** Avatar Url */
            avatar_url: string | null;
            /** Department */
            department?: string | null;
            /** Display Name */
            display_name: string;
            /** Email */
            email: string | null;
            /**
             * First Name
             * @default
             */
            first_name: string;
            /** Id */
            id: string;
            /** Last Name */
            last_name?: string | null;
            /** Names Confirmed At */
            names_confirmed_at?: string | null;
            /** Phone */
            phone?: string | null;
            /** Platform Role */
            platform_role: string;
            /** Preferred Language */
            preferred_language: string;
        };
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, unknown>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
        /**
         * ViewItem
         * @description One row in one of the five views.
         *
         *     Obligations and self-set reminders both become this. A person does not
         *     care which table a thing came from — "call the bank at 4" and "B owes me
         *     the deck" belong in the same list, sorted by when they matter — and
         *     making the clients merge two differently-shaped collections is how you
         *     get two clients that merge them differently.
         *
         *     `source` survives for the things that genuinely differ: only an
         *     obligation has an event log. Pausing used to be on that list and is not
         *     any more — item 7, stage 3 — which is one fewer reason for the two
         *     halves to exist.
         */
        ViewItem: {
            /**
             * Auto
             * @default false
             */
            auto: boolean;
            /** Conversation Id */
            conversation_id?: string | null;
            /** Deadline At */
            deadline_at: string | null;
            /** For Text */
            for_text?: string | null;
            /** Id */
            id: string;
            /**
             * Importance
             * @default normal
             */
            importance: string;
            /** Kind */
            kind?: string | null;
            /** Other Party Id */
            other_party_id?: string | null;
            /** Other Party Name */
            other_party_name?: string | null;
            /**
             * Paused
             * @default false
             */
            paused: boolean;
            /** Place Id */
            place_id?: string | null;
            /** Place Label */
            place_label?: string | null;
            /** Place Text */
            place_text?: string | null;
            /**
             * Role
             * @enum {string}
             */
            role: "mine" | "theirs" | "self";
            /**
             * Source
             * @enum {string}
             */
            source: "obligation" | "reminder";
            /** Source Kind */
            source_kind?: string | null;
            /** Source Ref */
            source_ref?: string | null;
            /** State */
            state: string;
            /** State Label */
            state_label: string;
            /** Title */
            title: string;
            /**
             * Trigger
             * @default none
             */
            trigger: string;
            /**
             * Undoable
             * @default false
             */
            undoable: boolean;
        };
        /** VoiceNoteInput */
        VoiceNoteInput: {
            /** Duration Ms */
            duration_ms: number;
            /** Waveform Peaks */
            waveform_peaks?: number[];
        };
        /** VoiceNoteOut */
        VoiceNoteOut: {
            /** Duration Ms */
            duration_ms: number;
            /** Language */
            language?: string | null;
            /** Transcript */
            transcript?: string | null;
            /** Waveform Peaks */
            waveform_peaks: number[];
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    health_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthResponse"];
                };
            };
        };
    };
    ready_ready_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReadyResponse"];
                };
            };
        };
    };
    list_groups_v1_admin_groups_get: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                search?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminGroupPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_group_v1_admin_groups_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["toktok__modules__admin__schemas__CreateGroupRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminGroup"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_group_v1_admin_groups__conversation_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminGroup"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    archive_group_v1_admin_groups__conversation_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_group_v1_admin_groups__conversation_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateGroupRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminGroup"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_members_v1_admin_groups__conversation_id__members_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GroupMembersRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminGroup"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_member_v1_admin_groups__conversation_id__members__user_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminGroup"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_roles_v1_admin_roles_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: string[];
                    };
                };
            };
        };
    };
    stats_v1_admin_stats_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminStats"];
                };
            };
        };
    };
    list_users_v1_admin_users_get: {
        parameters: {
            query?: {
                department?: string | null;
                is_active?: boolean | null;
                limit?: number;
                offset?: number;
                role?: string | null;
                search?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminUserPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_v1_admin_users__user_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminUser"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_user_v1_admin_users__user_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateUserRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminUser"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_reset_link_v1_admin_users__user_id__reset_link_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResetLink"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    issue_temporary_password_v1_admin_users__user_id__temporary_password_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TemporaryPassword"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    route_transcript_v1_ai_route_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RouteTranscriptRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RoutingOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_routing_v1_ai_routings__routing_id__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                routing_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    confirm_routing_v1_ai_routings__routing_id__confirm_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                routing_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmRoutingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RoutingDelivery"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    send_routing_v1_ai_routings__routing_id__send_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                routing_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RoutingDelivery"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_routing_v1_ai_routings__routing_id__undo_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                routing_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    transcribe_v1_ai_transcribe_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_transcribe_v1_ai_transcribe_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TranscriptOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    login_v1_auth_login_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LoginRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthSession"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    logout_v1_auth_logout_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LogoutRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    me_v1_auth_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserSummary"];
                };
            };
        };
    };
    change_password_v1_auth_password_change_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangePasswordRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    forgot_password_v1_auth_password_forgot_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ForgotPasswordRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reset_password_v1_auth_password_reset_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PasswordResetRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    refresh_v1_auth_refresh_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RefreshRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthSession"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    register_v1_auth_register_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegisterRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuthSession"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_contacts_v1_contacts_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ContactListResponse"];
                };
            };
        };
    };
    add_contact_v1_contacts_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddContactRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ContactSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_contact_v1_contacts__contact_user_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                contact_user_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EditContactRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ContactSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_call_optouts_v1_contacts_call_optouts_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CallOptoutListResponse"];
                };
            };
        };
    };
    add_call_optout_v1_contacts_call_optouts_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddCallOptoutRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CallOptoutOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_call_optout_v1_contacts_call_optouts__optout_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                optout_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    who_it_could_be_v1_contacts_who_get: {
        parameters: {
            query: {
                said: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["toktok__modules__contacts__router__WhoItCouldBeResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_conversations_v1_conversations_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationListResponse"];
                };
            };
        };
    };
    get_conversation_v1_conversations__conversation_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    set_archived_v1_conversations__conversation_id__archive_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ArchiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    set_assist_v1_conversations__conversation_id__assist_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AssistSetting"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_messages_v1_conversations__conversation_id__messages_get: {
        parameters: {
            query?: {
                /** @description Everything after this sequence, oldest first. Reconnect path. */
                after_seq?: number | null;
                /** @description The page above this sequence. Scrollback path. */
                before_seq?: number | null;
                limit?: number;
            };
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MessagePage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    send_message_v1_conversations__conversation_id__messages_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SendMessageRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MessageOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    mark_read_v1_conversations__conversation_id__read_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MarkReadRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MarkReadResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    open_direct_v1_conversations_direct_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OpenDirectRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_documents_v1_documents_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DocumentListResponse"];
                };
            };
        };
    };
    upload_document_v1_documents_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_upload_document_v1_documents_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DocumentOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_document_v1_documents__document_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DocumentOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_document_v1_documents__document_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    ask_document_v1_documents__document_id__ask_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AskRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AnswerOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    document_history_v1_documents__document_id__questions_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                document_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HistoryOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    analyse_attachment_v1_documents_attachments__attachment_id__post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attachment_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Already analysed; the stored reading. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DocumentOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_group_v1_groups_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["toktok__modules__conversations__group_router__CreateGroupRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_group_v1_groups__conversation_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rename_group_v1_groups__conversation_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RenameGroupRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_invite_v1_groups__conversation_id__invites_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateInviteRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InviteOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_members_v1_groups__conversation_id__members_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddMembersRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_member_v1_groups__conversation_id__members__member_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
                member_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    change_role_v1_groups__conversation_id__members__member_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
                member_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangeRoleRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    set_muted_v1_groups__conversation_id__mute_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MuteRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    transfer_ownership_v1_groups__conversation_id__transfer__member_id__post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
                member_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    revoke_invite_v1_groups_invites__invite_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invite_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    join_by_invite_v1_groups_join_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["JoinByInviteRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConversationSummary"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_languages_v1_languages_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LanguageListResponse"];
                };
            };
        };
    };
    read_ledger_v1_ledger_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LedgerResponse"];
                };
            };
        };
    };
    create_entry_v1_ledger_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateEntryRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntryResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_entry_v1_ledger__entry_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entry_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_entry_v1_ledger__entry_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entry_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateEntryRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntryResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pay_entry_v1_ledger__entry_id__pay_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entry_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["PayRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntryResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reopen_entry_v1_ledger__entry_id__reopen_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entry_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntryResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_entry_v1_ledger__entry_id__undo_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                entry_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntryResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    read_share_for_message_v1_location_messages__message_id__share_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                message_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ShareTrackOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_share_v1_location_shares_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StartShareRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ShareOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    read_share_v1_location_shares__share_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                share_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ShareTrackOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    publish_point_v1_location_shares__share_id__points_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                share_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PublishPointRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ShareOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    stop_share_v1_location_shares__share_id__stop_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                share_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StopShareRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ShareOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_url_v1_media_attachments__attachment_id__url_get: {
        parameters: {
            query?: {
                /** @description Thumbnails fall back to the original until the worker has run. */
                variant?: "original" | "thumbnail";
            };
            header?: never;
            path: {
                attachment_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DownloadUrl"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_upload_ticket_v1_media_conversations__conversation_id__uploads_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                conversation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UploadTicketRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UploadTicket"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_message_v1_messages__message_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                message_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MessageOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_message_v1_messages__message_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                message_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EditMessageRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MessageOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    speak_message_v1_messages__message_id__speak_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                message_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SpeakRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpokenMessage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    translate_message_v1_messages__message_id__translate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                message_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TranslateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TranslatedMessage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_deliveries_v1_notifications_deliveries_get: {
        parameters: {
            query?: {
                limit?: number;
                message_id?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeliveryListResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_devices_v1_notifications_devices_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeviceListResponse"];
                };
            };
        };
    };
    register_device_v1_notifications_devices_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RegisterDeviceRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeviceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unregister_device_v1_notifications_devices_delete: {
        parameters: {
            query: {
                /** @description The token to forget. */
                push_token: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    record_receipt_v1_notifications_receipts_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReceiptRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_obligations_v1_obligations_get: {
        parameters: {
            query?: {
                role?: string;
                state?: string[] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationListResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    write_down_a_task_v1_obligations_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TypedTaskRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_obligation_v1_obligations__obligation_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_obligation_v1_obligations__obligation_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateObligationRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    accept_obligation_v1_obligations__obligation_id__accept_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_obligation_v1_obligations__obligation_id__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    complete_obligation_v1_obligations__obligation_id__complete_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    confirm_task_v1_obligations__obligation_id__confirm_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ConfirmTaskRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    decline_obligation_v1_obligations__obligation_id__decline_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_obligation_v1_obligations__obligation_id__delete_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    dismiss_task_v1_obligations__obligation_id__dismiss_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pause_obligation_v1_obligations__obligation_id__pause_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reassign_obligation_v1_obligations__obligation_id__reassign_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReassignRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resume_obligation_v1_obligations__obligation_id__resume_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    snooze_obligation_v1_obligations__obligation_id__snooze_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SnoozeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    stop_asking_v1_obligations__obligation_id__stop_asking_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    undo_task_v1_obligations__obligation_id__undo_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    who_it_could_be_v1_obligations__obligation_id__who_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["toktok__modules__obligations__schemas__WhoItCouldBeResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    hand_over_v1_obligations__obligation_id__who_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                obligation_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["HandOverRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    clear_done_v1_obligations_clear_done_post: {
        parameters: {
            query?: {
                timezone?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClearedResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    report_crossing_v1_obligations_crossings_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CrossingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CrossingResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_fences_v1_obligations_fences_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FenceListResponse"];
                };
            };
        };
    };
    obligation_views_v1_obligations_views_get: {
        parameters: {
            query?: {
                timezone?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationViewsResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_places_v1_places_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlaceListResponse"];
                };
            };
        };
    };
    save_place_v1_places_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SavePlaceRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    forget_place_v1_places__place_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                place_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_place_v1_places__place_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                place_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdatePlaceRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    confirm_place_v1_places_mentioned_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmPlaceRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlaceOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resolve_place_v1_places_resolve_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ResolvePlaceRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResolvePlaceResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_recordings_v1_recordings_get: {
        parameters: {
            query?: {
                kind?: ("meeting" | "call") | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecordingListResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    start_recording_v1_recordings_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StartRecordingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StartRecordingResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_recording_v1_recordings__recording_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecordingOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_recording_v1_recordings__recording_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rename_recording_v1_recordings__recording_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RenameRecordingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecordingOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    attach_recording_v1_recordings__recording_id__attach_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AttachRecordingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecordingOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    play_recording_v1_recordings__recording_id__audio_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlaybackResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    recording_obligations_v1_recordings__recording_id__obligations_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ObligationListResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    retry_recording_v1_recordings__recording_id__retry_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecordingOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    set_speakers_v1_recordings__recording_id__speakers_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SetSpeakersRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SetSpeakersResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    translate_recording_v1_recordings__recording_id__translate_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                recording_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TranslateRecordingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecordingOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_reminders_v1_reminders_get: {
        parameters: {
            query?: {
                include_done?: boolean;
                timezone?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderListResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_reminder_v1_reminders_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateReminderRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_reminder_v1_reminders__reminder_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_reminder_v1_reminders__reminder_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_reminder_v1_reminders__reminder_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateReminderRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    complete_reminder_v1_reminders__reminder_id__complete_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_reminder_v1_reminders__reminder_id__delete_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pause_reminder_v1_reminders__reminder_id__pause_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    resume_reminder_v1_reminders__reminder_id__resume_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    snooze_reminder_v1_reminders__reminder_id__snooze_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                reminder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SnoozeReminderRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    parse_reminder_v1_reminders_parse_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ParseReminderRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReminderPreview"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_v1_users__user_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PublicProfile"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_me_v1_users_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OwnProfile"];
                };
            };
        };
    };
    update_me_v1_users_me_patch: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateProfileRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OwnProfile"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    confirm_avatar_v1_users_me_avatar_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmAvatarRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OwnProfile"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_avatar_upload_v1_users_me_avatar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AvatarUploadRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AvatarUploadTicket"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}
