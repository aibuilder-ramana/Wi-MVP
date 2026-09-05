package com.wi.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.lifecycle.ViewModelProvider
import com.wi.app.state.ChatViewModel
import com.wi.app.state.WiViewModel
import com.wi.app.sync.GmailCalendarSyncWorker
import com.wi.app.ui.WiApp
import com.wi.app.ui.theme.WiTheme

class MainActivity : ComponentActivity() {

    private val viewModel: WiViewModel by viewModels {
        object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : androidx.lifecycle.ViewModel> create(modelClass: Class<T>): T =
                WiViewModel(application) as T
        }
    }

    private val chatViewModel: ChatViewModel by viewModels {
        object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : androidx.lifecycle.ViewModel> create(modelClass: Class<T>): T =
                ChatViewModel(application) as T
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        GmailCalendarSyncWorker.schedule(applicationContext)
        setContent {
            WiTheme {
                WiApp(viewModel = viewModel, chatViewModel = chatViewModel)
            }
        }
    }
}