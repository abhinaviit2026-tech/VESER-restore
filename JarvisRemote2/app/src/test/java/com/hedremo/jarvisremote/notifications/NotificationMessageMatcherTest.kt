package com.hedremo.jarvisremote.notifications

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationMessageMatcherTest {

    @Test
    fun `exact recipient and app selects newest message in that conversation`() {
        val older = message("old", MessagingApp.WHATSAPP, "Mumma", 10)
        val newer = message("new", MessagingApp.WHATSAPP, "Mumma", 20)

        val selection = NotificationMessageMatcher.select(
            listOf(older, newer),
            senderQuery = "mumma",
            appQuery = "WhatsApp"
        )

        assertEquals("new", selection.selected?.id)
        assertTrue(selection.ambiguous.isEmpty())
    }

    @Test
    fun `same recipient on two apps requires clarification`() {
        val selection = NotificationMessageMatcher.select(
            listOf(
                message("wa", MessagingApp.WHATSAPP, "Aman", 20),
                message("ig", MessagingApp.INSTAGRAM, "Aman", 30)
            ),
            senderQuery = "Aman"
        )

        assertNull(selection.selected)
        assertEquals(2, selection.ambiguous.size)
    }

    @Test
    fun `app alias narrows an otherwise ambiguous recipient`() {
        val selection = NotificationMessageMatcher.select(
            listOf(
                message("wa", MessagingApp.WHATSAPP, "Aman", 20),
                message("ig", MessagingApp.INSTAGRAM, "Aman", 30)
            ),
            senderQuery = "Aman",
            appQuery = "insta"
        )

        assertEquals("ig", selection.selected?.id)
        assertTrue(selection.ambiguous.isEmpty())
    }

    @Test
    fun `matching a group author requires group confirmation`() {
        val groupMessage = message(
            id = "group",
            app = MessagingApp.WHATSAPP,
            sender = "Aman",
            timestamp = 30,
            replyTarget = "College Friends",
            isGroup = true
        )

        val selection = NotificationMessageMatcher.select(
            listOf(groupMessage),
            senderQuery = "Aman",
            appQuery = "WhatsApp"
        )

        assertEquals("group", selection.selected?.id)
        assertTrue(selection.matchedGroupAuthorOnly)
    }

    @Test
    fun `matching group name confirms actual reply target`() {
        val groupMessage = message(
            id = "group",
            app = MessagingApp.WHATSAPP,
            sender = "Aman",
            timestamp = 30,
            replyTarget = "College Friends",
            isGroup = true
        )

        val selection = NotificationMessageMatcher.select(
            listOf(groupMessage),
            senderQuery = "college friends"
        )

        assertEquals("group", selection.selected?.id)
        assertFalse(selection.matchedGroupAuthorOnly)
    }

    private fun message(
        id: String,
        app: MessagingApp,
        sender: String,
        timestamp: Long,
        replyTarget: String = sender,
        isGroup: Boolean = false
    ) = InboxMessage(
        id = id,
        app = app,
        sender = sender,
        replyTarget = replyTarget,
        conversationTitle = replyTarget.takeIf { isGroup },
        preview = "hello",
        receivedAtMs = timestamp,
        isGroupConversation = isGroup,
        canReply = true
    )
}
